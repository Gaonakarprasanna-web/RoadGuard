from django.contrib import admin

from .models import DailyStats


@admin.register(DailyStats)
class DailyStatsAdmin(admin.ModelAdmin):
    list_display = ("date", "anomaly_type", "is_resolved", "total_count")
    list_filter = ("date", "anomaly_type", "is_resolved")
    ordering = ("-date",)
