from django.contrib.auth import get_user_model
from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse
import requests

from .exporters import CKANExportError, fetch_dataset_page
from .models import ExportJob
from .tasks import run_export_job


@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'}})
class ExportProgressTests(TestCase):
    @patch('dashboard.tasks.fetch_edrpou_lookup')
    @patch('dashboard.tasks.collect_all_datasets', return_value=([{'name': 'demo'}], 1))
    def test_progress_io_error_does_not_abort_csv(self, collect, lookup):
        job = ExportJob.objects.create(
            action=ExportJob.ACTION_DATASETS, base_url='https://example.org', api_key='test',
        )

        def fetch(*args, progress_callback):
            with patch.object(ExportJob, 'save', side_effect=OperationalError('disk I/O error')) as save:
                for index in range(1, 13):
                    progress_callback(index, 12, 'org')
                self.assertEqual(save.call_count, 3)
            return {}

        lookup.side_effect = fetch
        with self.assertLogs('dashboard.tasks', level='WARNING'):
            run_export_job.run(str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, ExportJob.STATUS_SUCCESS)
        self.assertEqual(job.api_key, '')
        self.assertIn(b'demo', job.file.read())


class CKANExporterTests(TestCase):
    @override_settings(
        CKAN_REQUEST_TIMEOUT=(5, 60),
        CKAN_REQUEST_RETRIES=1,
        CKAN_RETRY_BACKOFF_SECONDS=0,
    )
    @patch('dashboard.exporters.requests.get')
    def test_fetch_dataset_page_reports_read_timeout_cleanly(self, mock_get):
        mock_get.side_effect = requests.ReadTimeout(
            "HTTPSConnectionPool(host='opendata.city-adm.lviv.ua', port=443): Read timed out."
        )

        with self.assertRaises(CKANExportError) as context:
            fetch_dataset_page(
                'https://opendata.city-adm.lviv.ua',
                {'q': '*:*', 'rows': 100},
                {'Accept': 'application/json'},
            )

        self.assertEqual(mock_get.call_count, 2)
        message = str(context.exception)
        self.assertIn('CKAN портал не відповів у відведений час', message)
        self.assertIn('CKAN_READ_TIMEOUT', message)
        self.assertNotIn('HTTPSConnectionPool', message)


class ExportJobDeleteViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(
            username='owner', email='owner@example.com', password='password'
        )
        self.other_user = User.objects.create_user(
            username='other', email='other@example.com', password='password'
        )
        self.job = ExportJob.objects.create(
            user=self.owner,
            action=ExportJob.ACTION_DATASETS,
            export_format=ExportJob.FORMAT_CSV,
            base_url='https://data.kr-rada.gov.ua',
            query='*:*',
            rows=10,
        )

    def test_owner_can_delete_export_job(self):
        self.client.force_login(self.owner)
        url = reverse('dashboard:export_delete', args=[self.job.id])
        response = self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(response.content, {'status': 'ok'})
        self.assertFalse(ExportJob.objects.filter(pk=self.job.pk).exists())

    def test_other_user_cannot_delete_foreign_job(self):
        self.client.force_login(self.other_user)
        url = reverse('dashboard:export_delete', args=[self.job.id])
        response = self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(ExportJob.objects.filter(pk=self.job.pk).exists())

    def test_unauthenticated_redirected(self):
        url = reverse('dashboard:export_delete', args=[self.job.id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/accounts/login/'))
        self.assertTrue(ExportJob.objects.filter(pk=self.job.pk).exists())
