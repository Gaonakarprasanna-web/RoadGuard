from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from anomalies.models import Anomaly, RepairFeedback
from anomalies.services import notify_report_decision, record_repair_status_update, repair_feedback_summary
from core.models import NotificationAlert, UserProfile

from .models import DailyStats
from .report_exports import build_report_excel, build_report_pdf, filtered_anomaly_queryset


@require_GET
def dashboard_page(request):
    recent_anomalies = Anomaly.objects.select_related("reported_by").all()
    suspicious_reports = (
        Anomaly.objects.select_related("reported_by", "fake_reviewed_by")
        .filter(fake_review_status__in=[Anomaly.REVIEW_POSSIBLE_FAKE, Anomaly.REVIEW_REJECTED, Anomaly.REVIEW_FAKE])
        .order_by("-fake_score", "-detected_at")[:50]
    )
    user_status_rows = (
        UserProfile.objects.select_related("user")
        .exclude(account_status=UserProfile.ACTIVE)
        .order_by("account_status", "user__username")[:50]
    )
    feedback_queryset = RepairFeedback.objects.select_related("user", "anomaly", "corporator").order_by("-created_at")
    complaint_response_rows = (
        Anomaly.objects.select_related("reported_by")
        .exclude(complaint_status=Anomaly.COMPLAINT_PENDING)
        .order_by("-accepted_at", "-rejected_at", "-updated_at")[:50]
    )
    return render(
        request,
        "dashboard/dashboard.html",
        {
            "recent_anomalies": recent_anomalies,
            "suspicious_reports": suspicious_reports,
            "user_status_rows": user_status_rows,
            "recent_feedback": feedback_queryset[:50],
            "feedback_summary": repair_feedback_summary(feedback_queryset),
            "complaint_response_rows": complaint_response_rows,
            "repair_status_choices": Anomaly.REPAIR_STATUS_CHOICES,
            "severity_choices": Anomaly.SEVERITY_CHOICES,
            "status_choices": (
                (Anomaly.PENDING, "Pending"),
                (Anomaly.VERIFIED, "Verified"),
                (Anomaly.FIXED, "Repaired"),
            ),
        },
    )


@login_required
@require_GET
def export_anomaly_report_pdf(request):
    queryset = filtered_anomaly_queryset(request.GET, request.user)
    return build_report_pdf(queryset)


@login_required
@require_GET
def export_anomaly_report_excel(request):
    queryset = filtered_anomaly_queryset(request.GET, request.user)
    return build_report_excel(queryset)


@staff_member_required
@require_POST
def update_repair_status(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    new_status = request.POST.get("repair_status", "").strip()
    valid_statuses = {value for value, _label in Anomaly.REPAIR_STATUS_CHOICES}
    if new_status not in valid_statuses:
        messages.error(request, "Choose a valid repair status.")
        return redirect("dashboard")

    expected_completion_date = request.POST.get("expected_completion_date") or None
    record_repair_status_update(
        anomaly,
        new_status=new_status,
        changed_by=request.user,
        assigned_repair_owner=request.POST.get("assigned_repair_owner", "").strip(),
        repair_notes=request.POST.get("repair_notes", "").strip(),
        expected_completion_date=expected_completion_date,
        before_repair_photo=request.FILES.get("before_repair_photo"),
        after_repair_photo=request.FILES.get("after_repair_photo"),
    )
    messages.success(request, f"Repair status updated for anomaly #{anomaly.id}.")
    return redirect("dashboard")


def flagged_report_message(anomaly):
    reasons = ", ".join(anomaly.fake_reasons or []) or "Manual admin review"
    return f"Report #{anomaly.id}: {reasons}"


def update_user_account_status(user, status, *, reason, days=None):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.account_status = status
    profile.account_status_reason = reason
    profile.suspension_until = timezone.now() + timedelta(days=days) if days else None
    profile.save(update_fields=["account_status", "account_status_reason", "suspension_until", "updated_at"])
    title = {
        UserProfile.WARNED: "Account warning issued",
        UserProfile.SUSPENDED: "Account temporarily suspended",
        UserProfile.BANNED: "Account banned",
        UserProfile.ACTIVE: "Account restored",
    }.get(status, "Account status updated")
    NotificationAlert.objects.create(
        user=user,
        title=title,
        message=reason,
        level=NotificationAlert.WARNING if status != UserProfile.ACTIVE else NotificationAlert.INFO,
    )
    return profile


@staff_member_required
@require_POST
def review_fake_report(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    action = request.POST.get("action", "").strip()
    note = request.POST.get("note", "").strip()
    now = timezone.now()

    if action == "approve":
        anomaly.fake_review_status = Anomaly.REVIEW_APPROVED
        anomaly.status = Anomaly.VERIFIED
        anomaly.is_verified = True
        anomaly.verified_at = anomaly.verified_at or now
        notify_report_decision(
            anomaly,
            "Report approved",
            f"Your {anomaly.get_anomaly_type_display().lower()} report has been approved by RoadGuard admin.",
            NotificationAlert.SUCCESS,
        )
        message = f"Report #{anomaly.id} approved."
    elif action == "reject":
        anomaly.fake_review_status = Anomaly.REVIEW_REJECTED
        anomaly.status = Anomaly.FIXED
        anomaly.is_verified = False
        anomaly.verified_at = None
        anomaly.fixed_at = anomaly.fixed_at or now
        notify_report_decision(
            anomaly,
            "Report rejected",
            "Your report was rejected after admin review because the submitted details could not be verified.",
            NotificationAlert.WARNING,
        )
        message = f"Report #{anomaly.id} rejected."
    elif action == "mark_fake":
        anomaly.fake_review_status = Anomaly.REVIEW_FAKE
        anomaly.status = Anomaly.FIXED
        anomaly.is_verified = False
        anomaly.verified_at = None
        anomaly.fixed_at = anomaly.fixed_at or now
        notify_report_decision(
            anomaly,
            "Report marked as fake",
            "Your report was marked as fake after admin review.",
            NotificationAlert.WARNING,
        )
        message = f"Report #{anomaly.id} marked as fake."
    elif action == "delete":
        anomaly.delete()
        messages.success(request, f"Report #{anomaly_id} deleted.")
        return redirect("dashboard")
    elif action in {"warn_user", "suspend_user", "ban_user"}:
        if not anomaly.reported_by:
            messages.error(request, "This report has no user account attached.")
            return redirect("dashboard")
        reason = note or flagged_report_message(anomaly)
        if action == "warn_user":
            update_user_account_status(anomaly.reported_by, UserProfile.WARNED, reason=reason)
            message = f"{anomaly.reported_by.username} warned."
        elif action == "suspend_user":
            update_user_account_status(anomaly.reported_by, UserProfile.SUSPENDED, reason=reason, days=7)
            message = f"{anomaly.reported_by.username} suspended for 7 days."
        else:
            update_user_account_status(
                anomaly.reported_by,
                UserProfile.BANNED,
                reason="Your account has been banned due to repeated fake reports.",
            )
            message = f"{anomaly.reported_by.username} banned."
    else:
        messages.error(request, "Choose a valid review action.")
        return redirect("dashboard")

    if action in {"approve", "reject", "mark_fake"}:
        anomaly.fake_review_notes = note
        anomaly.fake_reviewed_by = request.user
        anomaly.fake_reviewed_at = now
        anomaly.save(
            update_fields=[
                "fake_review_status",
                "fake_review_notes",
                "fake_reviewed_by",
                "fake_reviewed_at",
                "status",
                "is_verified",
                "verified_at",
                "fixed_at",
                "updated_at",
            ]
        )
    messages.success(request, message)
    return redirect("dashboard")


@require_GET
def dashboard_stats_api(request):
    type_counts = list(Anomaly.objects.values("anomaly_type").annotate(total=Count("id")).order_by("anomaly_type"))
    daily_counts = list(
        Anomaly.objects.annotate(day=TruncDate("detected_at"))
        .values("day")
        .annotate(total=Count("id"))
        .order_by("day")[:30]
    )
    severity_counts = list(Anomaly.objects.values("severity").annotate(total=Count("id")).order_by("severity"))
    city_counts = list(Anomaly.objects.values("city").annotate(total=Count("id")).order_by("-total")[:10])
    repair_counts = list(Anomaly.objects.values("repair_status").annotate(total=Count("id")).order_by("repair_status"))
    feedback_summary = RepairFeedback.objects.aggregate(
        total=Count("id"),
        average=Avg("rating"),
        positive=Count("id", filter=Q(satisfaction_status=RepairFeedback.SATISFIED)),
        partial=Count("id", filter=Q(satisfaction_status=RepairFeedback.PARTIALLY_SATISFIED)),
        negative=Count("id", filter=Q(satisfaction_status=RepairFeedback.NOT_SATISFIED)),
    )
    fake_report_count = Anomaly.objects.filter(fake_review_status__in=[Anomaly.REVIEW_POSSIBLE_FAKE, Anomaly.REVIEW_REJECTED, Anomaly.REVIEW_FAKE]).count()
    pending_review_count = Anomaly.objects.filter(fake_review_status=Anomaly.REVIEW_POSSIBLE_FAKE).count()
    banned_users_count = UserProfile.objects.filter(account_status=UserProfile.BANNED).count()
    accepted_complaints = Anomaly.objects.filter(complaint_status=Anomaly.COMPLAINT_ACCEPTED).count()
    rejected_complaints = Anomaly.objects.filter(complaint_status=Anomaly.COMPLAINT_REJECTED).count()
    today = timezone.localdate()
    overdue = Anomaly.objects.exclude(
        repair_status__in=[Anomaly.REPAIR_REPAIRED, Anomaly.REPAIR_CLOSED]
    ).filter(expected_completion_date__lt=today).count()
    stats_rows = DailyStats.objects.values("is_resolved").annotate(total=Sum("total_count"))
    resolved = next((row["total"] for row in stats_rows if row["is_resolved"]), 0) or 0
    unresolved = next((row["total"] for row in stats_rows if not row["is_resolved"]), 0) or 0
    total = resolved + unresolved
    resolution_rate = round((resolved / total) * 100, 1) if total else 0

    return JsonResponse(
        {
            "type_counts": type_counts,
            "daily_counts": [
                {"day": row["day"].strftime("%Y-%m-%d"), "total": row["total"]} for row in daily_counts
            ],
            "severity_counts": severity_counts,
            "city_counts": city_counts,
            "summary": {
                "total": total,
                "resolved": resolved,
                "unresolved": unresolved,
                "resolution_rate": resolution_rate,
                "repair_total_reported": Anomaly.objects.count(),
                "repair_in_progress": Anomaly.objects.filter(repair_status=Anomaly.REPAIR_IN_PROGRESS).count(),
                "repair_repaired": Anomaly.objects.filter(repair_status=Anomaly.REPAIR_REPAIRED).count(),
                "repair_overdue": overdue,
                "fake_report_count": fake_report_count,
                "pending_review_count": pending_review_count,
                "banned_users_count": banned_users_count,
                "accepted_complaints": accepted_complaints,
                "rejected_complaints": rejected_complaints,
                "repair_feedback_total": feedback_summary["total"] or 0,
                "repair_feedback_average": round(feedback_summary["average"] or 0, 1),
                "repair_feedback_positive": feedback_summary["positive"] or 0,
                "repair_feedback_partial": feedback_summary["partial"] or 0,
                "repair_feedback_negative": feedback_summary["negative"] or 0,
            },
            "repair_counts": repair_counts,
        }
    )
