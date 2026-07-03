from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from .forms import CorporatorForm
from .models import Anomaly, AuthorityNotificationLog, Corporator, RepairFeedback, RepairStatusUpdate, RoadAuthority
from .services import dispatch_authority_notifications, dispatch_corporator_notification_now, notify_report_decision, record_repair_status_update
from .utils import record_anomaly_image_metadata, update_daily_stats


class RepairStatusUpdateInline(admin.TabularInline):
    model = RepairStatusUpdate
    extra = 0
    can_delete = False
    readonly_fields = (
        "previous_status",
        "new_status",
        "assigned_repair_owner",
        "repair_notes",
        "expected_completion_date",
        "before_repair_photo",
        "after_repair_photo",
        "changed_by",
        "changed_at",
    )


class AuthorityNotificationLogInline(admin.TabularInline):
    model = AuthorityNotificationLog
    extra = 0
    can_delete = False
    readonly_fields = (
        "authority",
        "channel",
        "status",
        "recipient",
        "distance_m",
        "sent_latitude",
        "sent_longitude",
        "provider_message_id",
        "error_message",
        "sent_at",
        "created_at",
    )
    fields = readonly_fields


class RepairFeedbackInline(admin.TabularInline):
    model = RepairFeedback
    extra = 0
    can_delete = False
    readonly_fields = ("user", "corporator", "rating", "satisfaction_status", "comment", "proof_image", "created_at")
    fields = readonly_fields


@admin.register(Anomaly)
class AnomalyAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "anomaly_type",
        "severity",
        "status",
        "repair_status",
        "complaint_status",
        "fake_review_status",
        "fake_score",
        "road_name",
        "city",
        "region",
        "confidence_score",
        "evidence_preview",
        "reported_by",
        "is_verified",
        "detected_at",
    )
    list_filter = ("anomaly_type", "severity", "status", "repair_status", "complaint_status", "fake_review_status", "is_verified", "city", "region", "source")
    search_fields = ("road_name", "city", "region", "device_id", "sensor_event", "assigned_repair_owner", "reported_by__username", "fake_review_notes")
    ordering = ("-detected_at",)
    readonly_fields = ("evidence_preview", "evidence_metadata", "detected_at", "updated_at", "verified_at", "fixed_at", "repair_status_updated_at", "fake_reviewed_at")
    actions = (
        "mark_verified",
        "mark_fixed",
        "mark_pending",
        "mark_repair_in_progress",
        "mark_repair_repaired",
        "mark_repair_closed",
        "notify_matched_corporator",
        "approve_reports",
        "reject_reports",
        "mark_reports_fake",
    )
    inlines = (RepairStatusUpdateInline, AuthorityNotificationLogInline, RepairFeedbackInline)

    fieldsets = (
        (
            "Anomaly Report",
            {
                "fields": (
                    "anomaly_type",
                    "severity",
                    "status",
                    "repair_status",
                    "confidence_score",
                    "classification_source",
                    "evidence_preview",
                    "annotated_frame",
                )
            },
        ),
        (
            "Location and Vehicle",
            {
                "fields": (
                    ("latitude", "longitude"),
                    ("road_name", "city", "region"),
                    ("vehicle_speed", "impact_score", "heading"),
                    ("lane_direction", "source", "device_id"),
                    "evidence_metadata",
                )
            },
        ),
        (
            "Repair Tracking",
            {
                "fields": (
                    "assigned_repair_owner",
                    "repair_notes",
                    "complaint_status",
                    "rejection_reason",
                    ("accepted_at", "rejected_at", "corporator_response_time"),
                    "corporator_notes",
                    "expected_completion_date",
                    ("before_repair_photo", "after_repair_photo"),
                    "repair_status_updated_at",
                )
            },
        ),
        (
            "Operations Review",
            {
                "fields": (
                    "sensor_event",
                    "sensor_payload",
                    ("fake_review_status", "fake_score"),
                    "fake_reasons",
                    "fake_review_notes",
                    ("fake_reviewed_by", "fake_reviewed_at"),
                    "notes",
                    "review_notes",
                    "reported_by",
                    "is_verified",
                    ("detected_at", "updated_at"),
                    ("verified_at", "fixed_at"),
                )
            },
        ),
    )

    @admin.display(description="Evidence")
    def evidence_preview(self, obj):
        if not obj or not obj.annotated_frame:
            return "No evidence image"
        return format_html(
            '<a href="{0}" target="_blank" rel="noopener">'
            '<img src="{0}" alt="Anomaly evidence" style="width: 120px; height: 80px; object-fit: cover; border-radius: 8px;" />'
            "</a>",
            obj.annotated_frame.url,
        )

    @admin.display(description="Evidence Metadata")
    def evidence_metadata(self, obj):
        if not obj:
            return "-"
        return format_html(
            "Type: <strong>{}</strong><br>"
            "GPS: {}, {}<br>"
            "Detected: {}<br>"
            "Device: {}",
            obj.get_anomaly_type_display(),
            obj.latitude,
            obj.longitude,
            timezone.localtime(obj.detected_at).strftime("%Y-%m-%d %H:%M:%S"),
            obj.device_id or "Unknown",
        )

    def save_model(self, request, obj, form, change):
        authority_alert_fields = {"anomaly_type", "severity", "latitude", "longitude", "road_name", "city", "region"}
        should_dispatch_authority_alert = not change or bool(authority_alert_fields & set(form.changed_data))
        if not change and obj.source == "mobile_app":
            obj.source = "admin"
        if change and "repair_status" in form.changed_data:
            original = Anomaly.objects.get(pk=obj.pk)
            obj.repair_status = original.repair_status
            super().save_model(request, obj, form, change)
            record_repair_status_update(
                obj,
                new_status=form.cleaned_data["repair_status"],
                changed_by=request.user,
                assigned_repair_owner=form.cleaned_data.get("assigned_repair_owner", ""),
                repair_notes=form.cleaned_data.get("repair_notes", ""),
                expected_completion_date=form.cleaned_data.get("expected_completion_date"),
                before_repair_photo=form.cleaned_data.get("before_repair_photo"),
                after_repair_photo=form.cleaned_data.get("after_repair_photo"),
            )
            record_anomaly_image_metadata(obj)
            update_daily_stats()
            return
        super().save_model(request, obj, form, change)
        record_anomaly_image_metadata(obj)
        if should_dispatch_authority_alert:
            dispatch_authority_notifications(obj)
        update_daily_stats()

    @admin.action(description="Mark selected anomalies as verified")
    def mark_verified(self, request, queryset):
        queryset.update(status=Anomaly.VERIFIED, is_verified=True, verified_at=timezone.now(), fixed_at=None)

    @admin.action(description="Mark selected anomalies as fixed")
    def mark_fixed(self, request, queryset):
        for anomaly in queryset:
            record_repair_status_update(anomaly, new_status=Anomaly.REPAIR_CLOSED, changed_by=request.user)

    @admin.action(description="Move selected anomalies back to pending")
    def mark_pending(self, request, queryset):
        for anomaly in queryset:
            record_repair_status_update(anomaly, new_status=Anomaly.REPAIR_REPORTED, changed_by=request.user)

    @admin.action(description="Set repair status to in progress")
    def mark_repair_in_progress(self, request, queryset):
        for anomaly in queryset:
            record_repair_status_update(anomaly, new_status=Anomaly.REPAIR_IN_PROGRESS, changed_by=request.user)

    @admin.action(description="Set repair status to repaired")
    def mark_repair_repaired(self, request, queryset):
        for anomaly in queryset:
            record_repair_status_update(anomaly, new_status=Anomaly.REPAIR_REPAIRED, changed_by=request.user)

    @admin.action(description="Set repair status to closed")
    def mark_repair_closed(self, request, queryset):
        for anomaly in queryset:
            record_repair_status_update(anomaly, new_status=Anomaly.REPAIR_CLOSED, changed_by=request.user)

    @admin.action(description="Notify matched corporator")
    def notify_matched_corporator(self, request, queryset):
        sent_count = 0
        skipped = []
        for anomaly in queryset:
            result = dispatch_corporator_notification_now(anomaly.id)
            if result.get("sent"):
                sent_count += 1
            else:
                skipped.append(f"#{anomaly.id}: {result.get('reason', 'not sent')}")
        if sent_count:
            self.message_user(request, f"Corporator notification sent/logged for {sent_count} anomaly record(s).")
        if skipped:
            self.message_user(request, "; ".join(skipped), level="WARNING")

    @admin.action(description="Approve selected fake-review reports")
    def approve_reports(self, request, queryset):
        now = timezone.now()
        for anomaly in queryset:
            anomaly.fake_review_status = Anomaly.REVIEW_APPROVED
            anomaly.status = Anomaly.VERIFIED
            anomaly.is_verified = True
            anomaly.verified_at = anomaly.verified_at or now
            anomaly.fake_reviewed_by = request.user
            anomaly.fake_reviewed_at = now
            anomaly.save(update_fields=["fake_review_status", "status", "is_verified", "verified_at", "fake_reviewed_by", "fake_reviewed_at", "updated_at"])
            dispatch_authority_notifications(anomaly)
            notify_report_decision(anomaly, "Report approved", "Your report has been approved by RoadGuard admin.")

    @admin.action(description="Reject selected reports")
    def reject_reports(self, request, queryset):
        now = timezone.now()
        for anomaly in queryset:
            anomaly.fake_review_status = Anomaly.REVIEW_REJECTED
            anomaly.status = Anomaly.FIXED
            anomaly.is_verified = False
            anomaly.fixed_at = anomaly.fixed_at or now
            anomaly.fake_reviewed_by = request.user
            anomaly.fake_reviewed_at = now
            anomaly.save(update_fields=["fake_review_status", "status", "is_verified", "fixed_at", "fake_reviewed_by", "fake_reviewed_at", "updated_at"])
            notify_report_decision(anomaly, "Report rejected", "Your report was rejected after admin review.")

    @admin.action(description="Mark selected reports as fake")
    def mark_reports_fake(self, request, queryset):
        now = timezone.now()
        for anomaly in queryset:
            anomaly.fake_review_status = Anomaly.REVIEW_FAKE
            anomaly.status = Anomaly.FIXED
            anomaly.is_verified = False
            anomaly.fixed_at = anomaly.fixed_at or now
            anomaly.fake_reviewed_by = request.user
            anomaly.fake_reviewed_at = now
            anomaly.save(update_fields=["fake_review_status", "status", "is_verified", "fixed_at", "fake_reviewed_by", "fake_reviewed_at", "updated_at"])
            notify_report_decision(anomaly, "Report marked as fake", "Your report was marked as fake after admin review.")


@admin.register(RepairStatusUpdate)
class RepairStatusUpdateAdmin(admin.ModelAdmin):
    list_display = ("id", "anomaly", "previous_status", "new_status", "assigned_repair_owner", "changed_by", "changed_at")
    list_filter = ("new_status", "changed_at")
    search_fields = ("anomaly__road_name", "anomaly__city", "assigned_repair_owner", "repair_notes")
    readonly_fields = (
        "anomaly",
        "previous_status",
        "new_status",
        "assigned_repair_owner",
        "repair_notes",
        "expected_completion_date",
        "before_repair_photo",
        "after_repair_photo",
        "changed_by",
        "changed_at",
    )


@admin.register(RoadAuthority)
class RoadAuthorityAdmin(admin.ModelAdmin):
    list_display = ("name", "authority_type", "area", "phone_number", "whatsapp_number", "email", "coverage_radius_m", "is_active")
    list_filter = ("authority_type", "is_active", "area")
    search_fields = ("name", "area", "phone_number", "whatsapp_number", "email")
    list_editable = ("is_active",)
    fieldsets = (
        ("Authority", {"fields": ("name", "authority_type", "area", "is_active", "notes")}),
        ("Contacts", {"fields": ("phone_number", "whatsapp_number", "email")}),
        ("Coverage", {"fields": (("latitude", "longitude"), "coverage_radius_m")}),
    )


@admin.register(Corporator)
class CorporatorAdmin(admin.ModelAdmin):
    form = CorporatorForm
    list_display = ("name", "area", "phone_number", "email", "coverage_radius_m", "is_active")
    list_filter = ("is_active", "area")
    search_fields = ("name", "area", "phone_number", "email")
    list_editable = ("is_active",)
    fieldsets = (
        ("Corporator", {"fields": ("name", "area", "is_active", "notes")}),
        ("Contacts", {"fields": ("phone_number", "email")}),
        ("Coverage", {"fields": ("coverage_radius_m",)}),
    )

    def save_model(self, request, obj, form, change):
        obj.authority_type = RoadAuthority.CORPORATOR
        obj.whatsapp_number = obj.phone_number
        super().save_model(request, obj, form, change)


@admin.register(AuthorityNotificationLog)
class AuthorityNotificationLogAdmin(admin.ModelAdmin):
    list_display = ("id", "anomaly", "authority", "channel", "status", "recipient", "distance_m", "sent_at", "created_at")
    list_filter = ("channel", "status", "created_at")
    search_fields = ("authority__name", "authority__area", "recipient", "message", "error_message", "anomaly__road_name")
    readonly_fields = (
        "anomaly",
        "authority",
        "channel",
        "status",
        "recipient",
        "message",
        "provider_message_id",
        "error_message",
        "distance_m",
        "sent_latitude",
        "sent_longitude",
        "sent_at",
        "created_at",
    )


@admin.register(RepairFeedback)
class RepairFeedbackAdmin(admin.ModelAdmin):
    list_display = ("id", "anomaly", "user", "corporator", "rating", "satisfaction_status", "created_at")
    list_filter = ("rating", "satisfaction_status", "created_at", "corporator")
    search_fields = ("anomaly__road_name", "anomaly__city", "user__username", "corporator__name", "corporator__area", "comment")
    readonly_fields = ("created_at",)
