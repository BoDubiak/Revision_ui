from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import ExportJob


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
