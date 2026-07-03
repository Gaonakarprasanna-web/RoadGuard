from django.contrib import admin

from .models import DetectionSession, VehicleTrackPoint


@admin.register(DetectionSession)
class DetectionSessionAdmin(admin.ModelAdmin):
    list_display = ("id", "started_at", "ended_at", "start_latitude", "start_longitude", "status")
    list_filter = ("status",)
    ordering = ("-started_at",)


@admin.register(VehicleTrackPoint)
class VehicleTrackPointAdmin(admin.ModelAdmin):
    list_display = ("id", "session", "latitude", "longitude", "recorded_at")
    list_filter = ("session__status",)
    ordering = ("-recorded_at",)
