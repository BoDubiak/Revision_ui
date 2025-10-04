import os

from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ckan_portal.settings')

app = Celery('ckan_portal')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()


@app.task(bind=True)
def debug_task(self):
    """Simple debug task to test Celery wiring."""
    return f'Request: {self.request!r}'
