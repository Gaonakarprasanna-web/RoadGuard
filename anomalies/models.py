from django.db import models
from django.conf import settings
from django.utils import timezone


class Anomaly(models.Model):
    POTHOLE = "pothole"
    CRACK = "crack"
    HUMP = "hump"
    ROAD_DAMAGE = "road_damage"
    ANOMALY_TYPES = [
        (POTHOLE, "Pothole"),
        (CRACK, "Crack"),
        (HUMP, "Road Hump"),
        (ROAD_DAMAGE, "Road Damage"),
    ]

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    SEVERITY_CHOICES = [
        (LOW, "Low"),
        (MEDIUM, "Medium"),
        (HIGH, "High"),
    ]

    PENDING = "pending"
    VERIFIED = "verified"
    FIXED = "fixed"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (VERIFIED, "Verified"),
        (FIXED, "Fixed"),
    ]

    REPAIR_REPORTED = "reported"
    REPAIR_VERIFIED = "verified"
    REPAIR_IN_PROGRESS = "in_progress"
    REPAIR_REPAIRED = "repaired"
    REPAIR_CLOSED = "closed"
    REPAIR_STATUS_CHOICES = [
        (REPAIR_REPORTED, "Reported"),
        (REPAIR_VERIFIED, "Verified"),
        (REPAIR_IN_PROGRESS, "In Progress"),
        (REPAIR_REPAIRED, "Repaired"),
        (REPAIR_CLOSED, "Closed"),
    ]
    REVIEW_CLEAR = "clear"
    REVIEW_POSSIBLE_FAKE = "possible_fake"
    REVIEW_APPROVED = "approved"
    REVIEW_REJECTED = "rejected"
    REVIEW_FAKE = "fake"
    FAKE_REVIEW_STATUS_CHOICES = [
        (REVIEW_CLEAR, "Clear"),
        (REVIEW_POSSIBLE_FAKE, "Possible Fake"),
        (REVIEW_APPROVED, "Approved"),
        (REVIEW_REJECTED, "Rejected"),
        (REVIEW_FAKE, "Fake"),
    ]
    COMPLAINT_PENDING = "pending"
    COMPLAINT_ACCEPTED = "accepted"
    COMPLAINT_REJECTED = "rejected"
    COMPLAINT_IN_PROGRESS = "in_progress"
    COMPLAINT_COMPLETED = "completed"
    COMPLAINT_STATUS_CHOICES = [
        (COMPLAINT_PENDING, "Pending"),
        (COMPLAINT_ACCEPTED, "Accepted"),
        (COMPLAINT_REJECTED, "Rejected"),
        (COMPLAINT_IN_PROGRESS, "In Progress"),
        (COMPLAINT_COMPLETED, "Completed"),
    ]
    REJECTION_DUPLICATE = "duplicate_issue"
    REJECTION_ALREADY_REPAIRED = "already_repaired"
    REJECTION_WRONG_LOCATION = "wrong_location"
    REJECTION_INVALID_REPORT = "invalid_report"
    REJECTION_OUT_OF_AREA = "not_under_my_area"
    REJECTION_FAKE = "fake_complaint"
    REJECTION_REASON_CHOICES = [
        (REJECTION_DUPLICATE, "Duplicate issue"),
        (REJECTION_ALREADY_REPAIRED, "Already repaired"),
        (REJECTION_WRONG_LOCATION, "Wrong location"),
        (REJECTION_INVALID_REPORT, "Invalid complaint"),
        (REJECTION_OUT_OF_AREA, "Outside assigned area"),
        (REJECTION_FAKE, "Fake complaint"),
    ]

    anomaly_type = models.CharField(max_length=30, choices=ANOMALY_TYPES)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    confidence_score = models.DecimalField(max_digits=5, decimal_places=2, default=0.80)
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default=MEDIUM)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    road_name = models.CharField(max_length=120, blank=True)
    city = models.CharField(max_length=80, blank=True)
    region = models.CharField(max_length=80, blank=True)
    vehicle_speed = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    impact_score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    heading = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    source = models.CharField(max_length=40, default="mobile_app")
    device_id = models.CharField(max_length=120, blank=True)
    sensor_event = models.CharField(max_length=120, blank=True)
    lane_direction = models.CharField(max_length=80, blank=True)
    notes = models.TextField(blank=True)
    review_notes = models.TextField(blank=True)
    repair_status = models.CharField(max_length=20, choices=REPAIR_STATUS_CHOICES, default=REPAIR_REPORTED)
    assigned_repair_owner = models.CharField(
        max_length=160,
        blank=True,
        help_text="Responsible engineer, contractor, or road authority team.",
    )
    repair_notes = models.TextField(blank=True)
    expected_completion_date = models.DateField(null=True, blank=True)
    before_repair_photo = models.FileField(upload_to="repair_photos/before/", blank=True, null=True)
    after_repair_photo = models.FileField(upload_to="repair_photos/after/", blank=True, null=True)
    repair_status_updated_at = models.DateTimeField(null=True, blank=True)
    complaint_status = models.CharField(max_length=20, choices=COMPLAINT_STATUS_CHOICES, default=COMPLAINT_PENDING)
    rejection_reason = models.CharField(max_length=40, choices=REJECTION_REASON_CHOICES, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    corporator_response_time = models.DateTimeField(null=True, blank=True)
    corporator_notes = models.TextField(blank=True)
    fake_review_status = models.CharField(max_length=30, choices=FAKE_REVIEW_STATUS_CHOICES, default=REVIEW_CLEAR)
    fake_score = models.PositiveSmallIntegerField(default=0)
    fake_reasons = models.JSONField(default=list, blank=True)
    fake_review_notes = models.TextField(blank=True)
    fake_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fake_report_reviews",
    )
    fake_reviewed_at = models.DateTimeField(null=True, blank=True)
    sensor_payload = models.JSONField(default=dict, blank=True)
    classification_source = models.CharField(max_length=50, default="rule_engine")
    detected_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    fixed_at = models.DateTimeField(null=True, blank=True)
    image = models.ImageField(upload_to="anomalies/", blank=True, null=True)
    annotated_frame = models.FileField(upload_to="anomaly_frames/", blank=True, null=True)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reported_anomalies",
    )
    assigned_corporator = models.ForeignKey(
        "RoadAuthority",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_complaints",
        limit_choices_to={"authority_type": "corporator"},
    )

    class Meta:
        ordering = ["-detected_at"]
        indexes = [
            models.Index(fields=["anomaly_type"]),
            models.Index(fields=["status"]),
            models.Index(fields=["city"]),
            models.Index(fields=["detected_at"]),
            models.Index(fields=["severity", "status"]),
            models.Index(fields=["repair_status"]),
            models.Index(fields=["complaint_status"]),
            models.Index(fields=["fake_review_status"]),
            models.Index(fields=["expected_completion_date"]),
            models.Index(fields=["source", "device_id"]),
            models.Index(fields=["assigned_corporator"]),
        ]

    def __str__(self):
        road = self.road_name or "Unknown road"
        return f"{self.get_anomaly_type_display()} on {road}"

    def save(self, *args, **kwargs):
        should_sync_image = not self.image and self.annotated_frame
        super().save(*args, **kwargs)
        if should_sync_image and self.annotated_frame and not self.image:
            self.image = self.annotated_frame.name
            type(self).objects.filter(pk=self.pk).update(image=self.image.name)

    @property
    def is_resolved(self):
        return self.status == self.FIXED

    def _existing_evidence_image(self):
        evidence_fields = (
            ("image", "Uploaded anomaly image"),
            ("annotated_frame", "Uploaded anomaly image"),
            ("before_repair_photo", "Before repair image"),
            ("after_repair_photo", "After repair image"),
        )
        for field_name, label in evidence_fields:
            image = getattr(self, field_name, None)
            if not image or not image.name:
                continue
            try:
                if image.storage.exists(image.name):
                    return image, label
            except (OSError, ValueError):
                continue
        return None, ""

    @property
    def evidence_image(self):
        image, _label = self._existing_evidence_image()
        return image

    @property
    def evidence_label(self):
        _image, label = self._existing_evidence_image()
        return label


class RepairStatusUpdate(models.Model):
    anomaly = models.ForeignKey(Anomaly, on_delete=models.CASCADE, related_name="repair_updates")
    previous_status = models.CharField(max_length=20, choices=Anomaly.REPAIR_STATUS_CHOICES, blank=True)
    new_status = models.CharField(max_length=20, choices=Anomaly.REPAIR_STATUS_CHOICES)
    assigned_repair_owner = models.CharField(max_length=160, blank=True)
    repair_notes = models.TextField(blank=True)
    expected_completion_date = models.DateField(null=True, blank=True)
    before_repair_photo = models.FileField(upload_to="repair_photos/before/", blank=True, null=True)
    after_repair_photo = models.FileField(upload_to="repair_photos/after/", blank=True, null=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repair_status_updates",
    )
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at"]
        indexes = [
            models.Index(fields=["anomaly", "changed_at"]),
            models.Index(fields=["new_status"]),
        ]

    def __str__(self):
        return f"Anomaly #{self.anomaly_id}: {self.previous_status or 'new'} to {self.new_status}"


class RoadAuthority(models.Model):
    CORPORATOR = "corporator"
    MUNICIPAL_OFFICE = "municipal_office"
    ROAD_AUTHORITY = "road_authority"
    AUTHORITY_TYPES = [
        (CORPORATOR, "Corporator"),
        (MUNICIPAL_OFFICE, "Municipal Office"),
        (ROAD_AUTHORITY, "Road Authority"),
    ]

    name = models.CharField(max_length=160)
    authority_type = models.CharField(max_length=30, choices=AUTHORITY_TYPES, default=CORPORATOR)
    area = models.CharField(max_length=160)
    phone_number = models.CharField(max_length=32, blank=True)
    whatsapp_number = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    coverage_radius_m = models.PositiveIntegerField(
        default=5000,
        help_text="Approximate responsibility radius from the authority location.",
    )
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    login_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="corporator_profile",
        help_text="Dedicated login account for this corporator dashboard.",
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["area", "name"]
        indexes = [
            models.Index(fields=["is_active", "area"]),
            models.Index(fields=["latitude", "longitude"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.area})"


class CorporatorManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(authority_type=RoadAuthority.CORPORATOR)


class Corporator(RoadAuthority):
    objects = CorporatorManager()

    class Meta:
        proxy = True
        ordering = ["area", "name"]
        verbose_name = "Corporator"
        verbose_name_plural = "Corporators"

    def save(self, *args, **kwargs):
        self.authority_type = RoadAuthority.CORPORATOR
        super().save(*args, **kwargs)


class AuthorityNotificationLog(models.Model):
    WHATSAPP = "whatsapp"
    SMS = "sms"
    EMAIL = "email"
    DASHBOARD = "dashboard"
    CHANNEL_CHOICES = [
        (WHATSAPP, "WhatsApp"),
        (SMS, "SMS"),
        (EMAIL, "Email"),
        (DASHBOARD, "Admin dashboard"),
    ]

    PENDING = "pending"
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (SENT, "Sent"),
        (SKIPPED, "Skipped"),
        (FAILED, "Failed"),
    ]

    anomaly = models.ForeignKey(Anomaly, on_delete=models.CASCADE, related_name="authority_notification_logs")
    authority = models.ForeignKey(RoadAuthority, on_delete=models.SET_NULL, null=True, blank=True, related_name="notification_logs")
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    recipient = models.CharField(max_length=254, blank=True)
    message = models.TextField(blank=True)
    provider_message_id = models.CharField(max_length=160, blank=True)
    error_message = models.TextField(blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    sent_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    sent_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["anomaly", "channel"]),
            models.Index(fields=["authority", "status"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        authority = self.authority.name if self.authority else "No authority"
        return f"{self.get_channel_display()} {self.status} for #{self.anomaly_id} to {authority}"


class RepairFeedback(models.Model):
    SATISFIED = "satisfied"
    PARTIALLY_SATISFIED = "partially_satisfied"
    NOT_SATISFIED = "not_satisfied"
    SATISFACTION_CHOICES = [
        (SATISFIED, "Satisfied"),
        (PARTIALLY_SATISFIED, "Partially Satisfied"),
        (NOT_SATISFIED, "Not Satisfied"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="repair_feedback")
    anomaly = models.ForeignKey(Anomaly, on_delete=models.CASCADE, related_name="repair_feedback")
    corporator = models.ForeignKey(
        RoadAuthority,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repair_feedback",
        limit_choices_to={"authority_type": RoadAuthority.CORPORATOR},
    )
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True)
    satisfaction_status = models.CharField(max_length=30, choices=SATISFACTION_CHOICES)
    proof_image = models.FileField(upload_to="repair_feedback/", blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "anomaly"], name="unique_repair_feedback_per_user_anomaly"),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1) & models.Q(rating__lte=5),
                name="repair_feedback_rating_1_to_5",
            ),
        ]
        indexes = [
            models.Index(fields=["anomaly", "created_at"]),
            models.Index(fields=["corporator", "created_at"]),
            models.Index(fields=["satisfaction_status"]),
        ]

    def __str__(self):
        return f"{self.rating} star feedback for anomaly #{self.anomaly_id}"
