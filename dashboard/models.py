
import uuid

from django.conf import settings
from django.db import models


class ExportJob(models.Model):
    ACTION_DATASETS = 'datasets'
    ACTION_RESOURCES = 'resources'
    ACTION_CHOICES = [
        (ACTION_DATASETS, 'Datasets'),
        (ACTION_RESOURCES, 'Resources'),
    ]

    FORMAT_CSV = 'csv'
    FORMAT_XLSX = 'xlsx'
    FORMAT_CHOICES = [
        (FORMAT_CSV, 'CSV'),
        (FORMAT_XLSX, 'Excel (XLSX)'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_STARTED = 'started'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_STARTED, 'In progress'),
        (STATUS_SUCCESS, 'Completed'),
        (STATUS_FAILED, 'Failed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='export_jobs',
    )
    action = models.CharField(max_length=32, choices=ACTION_CHOICES)
    export_format = models.CharField(max_length=8, choices=FORMAT_CHOICES, default=FORMAT_CSV)
    base_url = models.URLField()
    query = models.CharField(max_length=255, blank=True)
    rows = models.PositiveIntegerField(default=100)
    api_key = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    message = models.TextField(blank=True)
    file = models.FileField(upload_to='exports/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    total_datasets = models.PositiveIntegerField(null=True, blank=True)
    total_resources = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at',)

    def mark_started(self):
        from django.utils import timezone
        self.status = self.STATUS_STARTED
        self.started_at = timezone.now()
        self.message = 'Експорт виконується…'
        self.save(update_fields=['status', 'started_at', 'message'])

    def mark_success(self, message='', total_datasets=None, total_resources=None):
        from django.utils import timezone
        self.status = self.STATUS_SUCCESS
        self.message = message
        self.finished_at = timezone.now()
        updates = ['status', 'message', 'finished_at']
        if total_datasets is not None:
            self.total_datasets = total_datasets
            updates.append('total_datasets')
        if total_resources is not None:
            self.total_resources = total_resources
            updates.append('total_resources')
        self.save(update_fields=updates)

    def mark_failed(self, message):
        from django.utils import timezone
        self.status = self.STATUS_FAILED
        self.message = message
        self.finished_at = timezone.now()
        self.save(update_fields=['status', 'message', 'finished_at'])

    def clear_sensitive_data(self):
        if self.api_key:
            self.api_key = ''
            self.save(update_fields=['api_key'])

    def __str__(self):
        return f"Export {self.id} ({self.get_action_display()})"

    @property
    def is_finished(self):
        return self.status in {self.STATUS_SUCCESS, self.STATUS_FAILED}
