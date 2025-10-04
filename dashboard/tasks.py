
import logging
import re
from urllib.parse import urlparse

from celery import shared_task
from django.core.files.base import ContentFile
from django.utils import timezone

from .exporters import (
    CKANExportError,
    build_dataset_csv,
    build_dataset_xlsx,
    build_resources_csv,
    build_resources_xlsx,
    collect_all_datasets,
    fetch_edrpou_lookup,
)
from .models import ExportJob

logger = logging.getLogger(__name__)


@shared_task(bind=True)
def run_export_job(self, job_id: str):
    try:
        job = ExportJob.objects.get(pk=job_id)
    except ExportJob.DoesNotExist:
        logger.warning("Export job %s no longer exists", job_id)
        return

    job.mark_started()

    base_url = job.base_url.rstrip('/')
    params = {
        'q': job.query or '*:*',
        'rows': job.rows,
    }
    headers = {
        'User-Agent': 'CKAN Dashboard Export/1.0',
        'Accept': 'application/json',
    }
    if job.api_key:
        headers['Authorization'] = job.api_key

    try:
        datasets, total = collect_all_datasets(base_url, headers, params, job.total_datasets or None)
        job.total_datasets = total
    except CKANExportError as exc:
        job.mark_failed(str(exc))
        job.clear_sensitive_data()
        return
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Unexpected error while collecting datasets")
        job.mark_failed(f'Несподівана помилка: {exc}')
        job.clear_sensitive_data()
        return

    try:
        if job.action == ExportJob.ACTION_RESOURCES:
            if job.export_format == ExportJob.FORMAT_XLSX:
                file_bytes = build_resources_xlsx(datasets, base_url)
                extension = 'xlsx'
            else:
                file_bytes = build_resources_csv(datasets, base_url)
                extension = 'csv'
            job.total_resources = sum(len(item.get('resources') or []) for item in datasets)
        else:
            edrpou_lookup = fetch_edrpou_lookup(base_url, headers, datasets)
            if job.export_format == ExportJob.FORMAT_XLSX:
                file_bytes = build_dataset_xlsx(datasets, base_url, edrpou_lookup)
                extension = 'xlsx'
            else:
                file_bytes = build_dataset_csv(datasets, base_url, edrpou_lookup)
                extension = 'csv'
            job.total_resources = None

        timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
        parsed_url = urlparse(job.base_url)
        portal_segment = parsed_url.netloc or parsed_url.path.strip('/') or 'portal'
        portal_slug = re.sub(r'[^a-z0-9._-]+', '_', portal_segment.lower()).strip('._-') or 'portal'
        filename = f"{portal_slug}_{job.action}_{timestamp}.{extension}"
        job.file.save(filename, ContentFile(file_bytes), save=False)
        job.save(update_fields=['file', 'total_datasets', 'total_resources'])
        job.mark_success('Експорт завершено успішно.', job.total_datasets, job.total_resources)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Failed to render export for job %s", job_id)
        job.mark_failed(f'Не вдалося згенерувати файл експорту: {exc}')
    finally:
        job.clear_sensitive_data()
