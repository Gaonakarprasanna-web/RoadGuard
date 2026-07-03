from django.conf import settings
from django.db import models
from django.utils import timezone


class UserProfile(models.Model):
    ACTIVE = "active"
    WARNED = "warned"
    SUSPENDED = "suspended"
    BANNED = "banned"
    ACCOUNT_STATUS_CHOICES = [
        (ACTIVE, "Active"),
        (WARNED, "Warned"),
        (SUSPENDED, "Suspended"),
        (BANNED, "Banned"),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    full_name = models.CharField(max_length=120, blank=True)
    profile_image = models.ImageField(upload_to="profile_images/", blank=True, null=True)
    google_photo_url = models.URLField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    city = models.CharField(max_length=80, blank=True)
    vehicle_number = models.CharField(max_length=40, blank=True)
    notification_radius_km = models.PositiveIntegerField(default=2)
    wants_email_alerts = models.BooleanField(default=True)
    account_status = models.CharField(max_length=20, choices=ACCOUNT_STATUS_CHOICES, default=ACTIVE)
    suspension_until = models.DateTimeField(null=True, blank=True)
    account_status_reason = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.full_name or self.user.get_username()

    @property
    def avatar_url(self):
        if self.profile_image:
            return self.profile_image.url
        return self.google_photo_url

    @property
    def is_banned(self):
        return self.account_status == self.BANNED

    @property
    def is_suspended(self):
        if self.account_status != self.SUSPENDED:
            return False
        return self.suspension_until is None or self.suspension_until > timezone.now()

    @property
    def can_submit_reports(self):
        return not (self.is_banned or self.is_suspended)


class SavedRoute(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_routes")
    name = models.CharField(max_length=120)
    start_label = models.CharField(max_length=160)
    destination_label = models.CharField(max_length=160)
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name}: {self.start_label} to {self.destination_label}"

class RouteHistory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="route_history")
    start_label = models.CharField(max_length=160)
    destination_label = models.CharField(max_length=160)
    distance_km = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    warning_count = models.PositiveIntegerField(default=0)
    navigated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-navigated_at"]

    def __str__(self):
        return f"{self.start_label} to {self.destination_label}"


class NotificationAlert(models.Model):
    INFO = "info"
    WARNING = "warning"
    SUCCESS = "success"
    LEVEL_CHOICES = [
        (INFO, "Info"),
        (WARNING, "Warning"),
        (SUCCESS, "Success"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=140)
    message = models.TextField()
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default=INFO)
    related_anomaly = models.ForeignKey(
        "anomalies.Anomaly",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class DriverAlertEvent(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="driver_alert_events",
    )
    alert_type = models.CharField(max_length=60)
    message = models.TextField()
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    route_label = models.CharField(max_length=320, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.alert_type}: {self.message[:60]}"


class EmergencyEvent(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="emergency_events",
    )
    event_type = models.CharField(max_length=60)
    message = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_label = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.event_type} at {self.created_at:%Y-%m-%d %H:%M}"
