from django.urls import path

from .views import DatasetSearchView, ExportJobStatusView, ExportJobDeleteView

app_name = 'dashboard'

urlpatterns = [
    path('', DatasetSearchView.as_view(), name='dataset_search'),
    path('exports/<uuid:pk>/', ExportJobStatusView.as_view(), name='export_status'),
    path('exports/<uuid:pk>/delete/', ExportJobDeleteView.as_view(), name='export_delete'),
]
