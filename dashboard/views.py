
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.views import View
from django.views.generic import FormView

from .exporters import CKANExportError, fetch_dataset_page
from .forms import DatasetSearchForm, CKAN_PORTAL_CHOICES, DEFAULT_CKAN_PORTAL
from .models import ExportJob
from .tasks import run_export_job


def logout_view(request):
    """Log the user out and redirect to configured destination."""
    logout(request)
    next_page = request.GET.get('next') or getattr(settings, 'LOGOUT_REDIRECT_URL', 'login')
    return redirect(next_page)


class DatasetSearchView(LoginRequiredMixin, FormView):
    template_name = 'dashboard/dataset_search.html'
    form_class = DatasetSearchForm

    def get_initial(self):
        initial = super().get_initial()
        configured = (getattr(settings, 'CKAN_BASE_URL', '') or '').rstrip('/')
        available_portals = [choice[0] for choice in CKAN_PORTAL_CHOICES]
        if configured in available_portals:
            initial.setdefault('base_url', configured)
        else:
            initial.setdefault('base_url', DEFAULT_CKAN_PORTAL)
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault('datasets', None)
        context.setdefault('error', None)
        context.setdefault('api_url', None)
        context.setdefault('total', 0)
        context['export_jobs'] = self._get_export_jobs()
        return context

    def _get_export_jobs(self):
        if not self.request.user.is_authenticated:
            return ExportJob.objects.none()
        return ExportJob.objects.filter(user=self.request.user).order_by('-created_at')[:10]

    def form_valid(self, form):
        context = self.get_context_data(form=form)
        action = self.request.POST.get('action', 'search')
        export_format = form.cleaned_data['export_format']
        base_url = form.cleaned_data['base_url'].rstrip('/')
        params = {
            'q': form.cleaned_data['query'] or '*:*',
            'rows': form.cleaned_data['rows'],
        }
        headers = {
            'User-Agent': 'CKAN Dashboard/1.0 (+https://example.com/dashboard)',
            'Accept': 'application/json',
        }
        api_key = (form.cleaned_data.get('api_key') or '').strip()
        if api_key:
            headers['Authorization'] = api_key

        try:
            datasets, total, api_url = fetch_dataset_page(base_url, params, headers)
        except CKANExportError as exc:
            context['datasets'] = []
            context['total'] = 0
            context['api_url'] = None
            context['error'] = str(exc)
            return self.render_to_response(context, status=502)

        context['total'] = total
        context['api_url'] = api_url
        context['base_portal_url'] = base_url
        for dataset in datasets:
            raw_json = json.dumps(dataset, ensure_ascii=False, indent=2)
            slug = dataset.get('name') or dataset.get('id') or ''
            dataset_url = f"{base_url}/dataset/{slug}" if slug else base_url
            dataset['dataset_url'] = dataset_url
            dataset['raw_json'] = raw_json
        context['datasets'] = datasets

        if action in {'download', 'download_resources'}:
            job = self._queue_export_job(action, export_format, base_url, params, api_key, total)
            messages.info(
                self.request,
                f'Завдання експорту додано в чергу (ID: {job.id}). Перевіряйте статус у блоці "Експорти".',
            )
            return redirect('dashboard:dataset_search')

        return self.render_to_response(context)

    def _queue_export_job(self, action, export_format, base_url, params, api_key, total):
        job_action = ExportJob.ACTION_DATASETS if action == 'download' else ExportJob.ACTION_RESOURCES

        job = ExportJob.objects.create(
            user=self.request.user if self.request.user.is_authenticated else None,
            action=job_action,
            export_format=export_format,
            base_url=base_url,
            query=params['q'],
            rows=int(params['rows']),
            api_key=api_key,
            total_datasets=total,
            message='Очікує на виконання.',
        )
        run_export_job.delay(str(job.id))
        return job

    def form_invalid(self, form):
        context = self.get_context_data(form=form, datasets=[])
        return self.render_to_response(context, status=400)


class ExportJobDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        job = get_object_or_404(ExportJob, pk=pk)
        if job.user_id and job.user_id != request.user.id:
            return HttpResponseForbidden('Немає доступу до цього експорту.')
        job.delete()
        return JsonResponse({'status': 'ok'})



class ExportJobStatusView(LoginRequiredMixin, View):
    def get(self, request, pk):
        job = get_object_or_404(ExportJob, pk=pk, user=request.user)
        data = {
            'id': str(job.id),
            'action': job.action,
            'status': job.status,
            'status_display': job.get_status_display(),
            'message': job.message,
            'created_at': job.created_at.isoformat(),
            'started_at': job.started_at.isoformat() if job.started_at else None,
            'finished_at': job.finished_at.isoformat() if job.finished_at else None,
            'total_datasets': job.total_datasets,
            'total_resources': job.total_resources,
        }
        if job.file:
            data['file_url'] = job.file.url
        return JsonResponse(data)
