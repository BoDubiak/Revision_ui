from django.contrib import admin

from .models import ExportJob


@admin.register(ExportJob)
class ExportJobAdmin(admin.ModelAdmin):
    list_display = ('id', 'action', 'status', 'created_at', 'finished_at', 'user')
    list_filter = ('action', 'status', 'created_at')
    search_fields = ('id', 'query', 'message')
    readonly_fields = ('created_at', 'started_at', 'finished_at')
