from django.db import models
from django.utils import timezone


class DetectionSession(models.Model):
    ACTIVE = "active"
    STOPPED = "stopped"
    STATUS_CHOICES = [
        (ACTIVE, "Active"),
        (STOPPED, "Stopped"),
    ]

    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(blank=True, null=True)
    start_latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    start_longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    end_latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    end_longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=ACTIVE)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"Session {self.pk} ({self.status})"


class VehicleTrackPoint(models.Model):
    session = models.ForeignKey(DetectionSession, related_name="track_points", on_delete=models.CASCADE)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["recorded_at", "id"]
        indexes = [
            models.Index(fields=["session", "recorded_at"]),
            models.Index(fields=["recorded_at"]),
        ]

    def __str__(self):
        return f"Track {self.session_id} @ {self.latitude}, {self.longitude}"
