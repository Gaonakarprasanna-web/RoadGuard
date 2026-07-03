import json
import math
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.contrib.auth.decorators import login_required
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Avg, Count, Q
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .forms import CorporatorForm
from .models import Anomaly, AuthorityNotificationLog, Corporator, RepairFeedback
from .services import (
    daily_report_context,
    dispatch_corporator_notification_now,
    dispatch_authority_notifications,
    dispatch_danger_alerts,
    evaluate_fake_report,
    find_nearest_corporator,
    find_duplicate_anomaly,
    coordinates_are_valid,
    corporator_for_feedback,
    COMPLETED_REPAIR_STATUSES,
    geocode_location_text,
    hotspot_analysis,
    is_dangerous_pothole,
    location_text_from_parts,
    merge_duplicate_anomaly,
    notify_complaint_response,
    repair_is_completed,
    record_initial_repair_issue,
    record_repair_status_update,
    render_daily_report_text,
    serialize_anomaly,
    weather_risk_for_location,
)
from .utils import (
    apply_live_payload,
    build_history_csv,
    build_history_excel,
    build_history_pdf,
    record_anomaly_image_metadata,
    update_daily_stats,
)


def traffic_color(level):
    return {"low": "#22c55e", "medium": "#facc15", "high": "#ef4444"}.get(level, "#22c55e")


def traffic_level_from_ratio(ratio):
    if ratio <= 0.45:
        return "high"
    if ratio <= 0.72:
        return "medium"
    return "low"


def positive_float(value, default):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def parse_coordinate(value, minimum, maximum):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if minimum <= parsed <= maximum:
        return parsed
    return None


def requires_gps_accuracy(payload):
    source = str(payload.get("source") or "").strip().lower()
    sensor_event = str(payload.get("sensor_event") or "").strip().lower()
    return source in {"live", "upload", "camera_ai", "upload_ai", "video_ai", "mobile_camera_ai"} or sensor_event == "camera_ai"


def current_user_corporator(user):
    if not getattr(user, "is_authenticated", False):
        return None
    email = str(getattr(user, "email", "") or "").strip()
    if not email:
        return None
    return Corporator.objects.filter(is_active=True, email__iexact=email).first()


def current_session_corporator(request):
    if request.session.get("roadguard_login_role") != "corporator":
        return None
    return current_user_corporator(request.user)


def corporator_dashboard_context(request):
    corporator = current_session_corporator(request)
    if corporator:
        return corporator, True
    if request.user.is_staff:
        corporator_id = request.GET.get("corporator_id")
        if corporator_id:
            preview = Corporator.objects.filter(is_active=True, pk=corporator_id).first()
            if preview:
                return preview, False
    return None, False


def assigned_complaints_for_corporator(corporator, limit=100):
    direct_ids = set(
        AuthorityNotificationLog.objects.filter(authority=corporator).values_list("anomaly_id", flat=True)
    )
    candidates = (
        Anomaly.objects.filter(anomaly_type__in=[Anomaly.POTHOLE, Anomaly.CRACK, Anomaly.HUMP, Anomaly.ROAD_DAMAGE])
        .filter(Q(assigned_corporator=corporator) | Q(id__in=direct_ids) | Q(status__in=[Anomaly.PENDING, Anomaly.VERIFIED, Anomaly.FIXED]))
        .order_by("-detected_at")[:limit]
    )
    assigned = []
    for anomaly in candidates:
        matched_corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)
        if matched_corporator == corporator or anomaly.id in direct_ids or anomaly.assigned_corporator_id == corporator.id:
            anomaly.matched_corporator = corporator
            anomaly.matched_corporator_distance_m = distance_m
            assigned.append(anomaly)
    return assigned


def corporator_owns_anomaly(request, anomaly):
    corporator = current_session_corporator(request)
    if not corporator:
        return None
    if anomaly.assigned_corporator_id == corporator.id:
        return corporator
    if AuthorityNotificationLog.objects.filter(anomaly=anomaly, authority=corporator).exists():
        return corporator
    matched_corporator, _distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)
    return corporator if matched_corporator == corporator else None


def estimate_toll_cost(distance_km, vehicle_type):
    vehicle_rates = {
        "bike": 0,
        "car": 95,
        "van": 145,
        "bus": 310,
        "truck": 330,
    }
    rate = vehicle_rates.get(vehicle_type, vehicle_rates["car"])
    if distance_km < 25 or rate == 0:
        return 0, 0
    plazas = max(1, math.ceil(distance_km / 70))
    return plazas * rate, plazas


def nearby_service_query(service_type, latitude, longitude, radius):
    service_tags = {
        "restaurant": "[amenity=restaurant]",
        "hotel": "[tourism=hotel]",
        "fuel": "[amenity=fuel]",
        "petrol": "[amenity=fuel]",
        "atm": "[amenity=atm]",
        "hospital": "[amenity=hospital]",
        "police": "[amenity=police]",
        "repair": "[shop=car_repair]",
        "ev": "[amenity=charging_station]",
        "bus": "[highway=bus_stop]",
        "railway": "[railway=station]",
        "metro": "[station=subway]",
    }
    if service_type == "transit":
        return (
            f"[out:json][timeout:12];("
            f"node(around:{radius},{latitude},{longitude})[highway=bus_stop];"
            f"node(around:{radius},{latitude},{longitude})[railway=station];"
            f"node(around:{radius},{latitude},{longitude})[station=subway];"
            f"way(around:{radius},{latitude},{longitude})[railway=station];"
            f"relation(around:{radius},{latitude},{longitude})[railway=station];"
            f");out center tags 30;"
        )
    tag = service_tags.get(service_type)
    if not tag:
        return ""
    return (
        f"[out:json][timeout:12];("
        f"node(around:{radius},{latitude},{longitude}){tag};"
        f"way(around:{radius},{latitude},{longitude}){tag};"
        f"relation(around:{radius},{latitude},{longitude}){tag};"
        f");out center tags 25;"
    )


def service_label(service_type):
    return {
        "fuel": "petrol pump",
        "petrol": "petrol pump",
        "hospital": "hospital",
        "police": "police station",
        "repair": "repair shop",
        "ev": "EV charging station",
        "bus": "bus stop",
        "railway": "railway station",
        "metro": "metro station",
        "transit": "public transport",
    }.get(service_type, service_type)


def overpass_place_payload(item, service_type, origin_latitude, origin_longitude):
    tags = item.get("tags") or {}
    latitude = item.get("lat") or (item.get("center") or {}).get("lat")
    longitude = item.get("lon") or (item.get("center") or {}).get("lon")
    if latitude is None or longitude is None:
        return None
    distance_m = haversine_distance_meters(origin_latitude, origin_longitude, latitude, longitude)
    return {
        "id": item.get("id"),
        "name": tags.get("name") or service_label(service_type),
        "service_type": service_type,
        "service_label": service_label(service_type),
        "latitude": latitude,
        "longitude": longitude,
        "distance_m": round(distance_m),
        "availability": tags.get("opening_hours") or tags.get("capacity") or "Availability not published",
        "tags": {
            key: value
            for key, value in tags.items()
            if key in {"name", "opening_hours", "capacity", "operator", "socket", "socket:type2", "railway", "highway", "station"}
        },
    }


def haversine_distance_meters(lat1, lon1, lat2, lon2):
    radius = 6371000
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    delta_phi = math.radians(float(lat2) - float(lat1))
    delta_lambda = math.radians(float(lon2) - float(lon1))
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def parse_route_points(raw_route):
    points = []
    for pair in str(raw_route or "").split(";"):
        try:
            lat, lng = [float(value) for value in pair.split(",", 1)]
        except (TypeError, ValueError):
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            points.append((lat, lng))
    return points[:40]


def sample_points(points, limit=8):
    if len(points) <= limit:
        return points
    step = max(1, math.ceil(len(points) / limit))
    sampled = points[::step]
    if sampled[-1] != points[-1]:
        sampled.append(points[-1])
    return sampled[:limit]


def nearby_anomaly_count(lat, lng, anomalies):
    return sum(
        1
        for anomaly in anomalies
        if abs(float(anomaly.latitude) - lat) <= 0.01 and abs(float(anomaly.longitude) - lng) <= 0.01
    )


def estimated_traffic_segments(points, bbox=None):
    if not points and bbox:
        south, west, north, east = bbox
        center_lat = (south + north) / 2
        points = [
            (center_lat, west + (east - west) * 0.18),
            (center_lat, west + (east - west) * 0.42),
            (center_lat, west + (east - west) * 0.66),
            (center_lat, west + (east - west) * 0.88),
        ]

    if len(points) < 2:
        return []

    lats = [point[0] for point in points]
    lngs = [point[1] for point in points]
    anomalies = list(
        Anomaly.objects.exclude(status=Anomaly.FIXED).filter(
            latitude__gte=min(lats) - 0.02,
            latitude__lte=max(lats) + 0.02,
            longitude__gte=min(lngs) - 0.02,
            longitude__lte=max(lngs) + 0.02,
        )
    )
    peak_hour = timezone.localtime().hour in {8, 9, 10, 17, 18, 19, 20}
    segments = []
    for index, (start, end) in enumerate(zip(points, points[1:])):
        mid_lat = (start[0] + end[0]) / 2
        mid_lng = (start[1] + end[1]) / 2
        nearby_count = nearby_anomaly_count(mid_lat, mid_lng, anomalies)
        if nearby_count >= 2 or (nearby_count and peak_hour):
            level = "high"
            speed_kmh = 18
        elif nearby_count or peak_hour or index % 3 == 1:
            level = "medium"
            speed_kmh = 34
        else:
            level = "low"
            speed_kmh = 52
        segments.append(
            {
                "coordinates": [start, end],
                "level": level,
                "color": traffic_color(level),
                "speed_kmh": speed_kmh,
                "source": "estimated",
            }
        )
    return segments


def tomtom_traffic_segments(points):
    api_key = os.environ.get("TOMTOM_API_KEY", "").strip()
    if not api_key:
        return []

    segments = []
    for lat, lng in sample_points(points):
        params = urlencode({"point": f"{lat},{lng}", "unit": "KMPH", "key": api_key})
        url = f"https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json?{params}"
        try:
            with urlopen(url, timeout=4) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception:
            continue
        flow = data.get("flowSegmentData") or {}
        current_speed = float(flow.get("currentSpeed") or 0)
        free_flow_speed = float(flow.get("freeFlowSpeed") or current_speed or 1)
        ratio = current_speed / free_flow_speed if free_flow_speed else 1
        level = traffic_level_from_ratio(ratio)
        coordinates = [
            (float(item["latitude"]), float(item["longitude"]))
            for item in ((flow.get("coordinates") or {}).get("coordinate") or [])
            if "latitude" in item and "longitude" in item
        ]
        if len(coordinates) < 2:
            continue
        segments.append(
            {
                "coordinates": coordinates,
                "level": level,
                "color": traffic_color(level),
                "speed_kmh": round(current_speed),
                "free_flow_kmh": round(free_flow_speed),
                "source": "tomtom",
            }
        )
    return segments


@require_GET
def map_view(request):
    saved_routes = request.user.saved_routes.all()[:8] if request.user.is_authenticated else []
    return render(request, "anomalies/map_view.html", {"saved_routes": saved_routes})


@require_GET
def history_view(request):
    anomaly_type = request.GET.get("type", "").strip()
    queryset = Anomaly.objects.all()
    if anomaly_type:
        queryset = queryset.filter(anomaly_type=anomaly_type)

    export_format = request.GET.get("export")
    if export_format == "csv":
        return build_history_csv(queryset)
    if export_format == "excel":
        return build_history_excel(queryset)
    if export_format == "pdf":
        return build_history_pdf(queryset)

    anomalies = list(queryset)
    user_feedback_ids = set()
    if request.user.is_authenticated:
        user_feedback_ids = set(
            RepairFeedback.objects.filter(user=request.user, anomaly__in=anomalies).values_list("anomaly_id", flat=True)
        )
    for anomaly in anomalies:
        anomaly.can_receive_feedback = repair_is_completed(anomaly)
        anomaly.user_has_feedback = anomaly.id in user_feedback_ids

    return render(
        request,
        "anomalies/history.html",
        {
            "anomalies": anomalies,
            "selected_type": anomaly_type,
            "type_choices": Anomaly.ANOMALY_TYPES,
            "satisfaction_choices": RepairFeedback.SATISFACTION_CHOICES,
        },
    )


@staff_member_required
@require_GET
def corporator_list_view(request):
    corporators = Corporator.objects.annotate(
        feedback_total=Count("repair_feedback"),
        feedback_average=Avg("repair_feedback__rating"),
    )
    latest_email_logs = {}
    for log in (
        AuthorityNotificationLog.objects.filter(channel=AuthorityNotificationLog.EMAIL)
        .select_related("authority", "anomaly")
        .order_by("-created_at")
    ):
        latest_email_logs.setdefault(log.anomaly_id, log)
    anomalies = (
        Anomaly.objects.filter(
            anomaly_type__in=[Anomaly.POTHOLE, Anomaly.CRACK, Anomaly.HUMP],
            latitude__isnull=False,
            longitude__isnull=False,
        )
        .exclude(status=Anomaly.FIXED)
        .order_by("-detected_at")[:50]
    )
    for anomaly in anomalies:
        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)
        anomaly.matched_corporator = corporator
        anomaly.matched_corporator_distance_m = distance_m
        anomaly.corporator_email_log = latest_email_logs.get(anomaly.id)
    recent_feedback = (
        RepairFeedback.objects.select_related("user", "anomaly", "corporator")
        .filter(corporator__isnull=False)
        .order_by("-created_at")[:50]
    )

    return render(
        request,
        "anomalies/corporators.html",
        {
            "corporators": corporators,
            "anomalies": anomalies,
            "recent_feedback": recent_feedback,
        },
    )


@login_required
@require_GET
def corporator_dashboard_view(request):
    corporator, can_act = corporator_dashboard_context(request)
    if not corporator:
        return render(
            request,
            "anomalies/corporator_dashboard.html",
            {
                "corporator": None,
                "can_act": False,
                "available_corporators": Corporator.objects.filter(is_active=True).order_by("area", "name") if request.user.is_staff else [],
                "complaints": [],
                "recent_feedback": [],
                "rejection_reason_choices": Anomaly.REJECTION_REASON_CHOICES,
                "complaint_progress_choices": (),
            },
            status=200,
        )
    complaints = assigned_complaints_for_corporator(corporator)
    mapped_complaints = [item for item in complaints if item.latitude and item.longitude]
    feedback = (
        RepairFeedback.objects.select_related("user", "anomaly")
        .filter(corporator=corporator)
        .order_by("-created_at")[:25]
    )
    notification_owner = corporator.login_user if corporator.login_user_id else request.user
    notifications = notification_owner.notifications.select_related("related_anomaly").all()[:10]
    stats = {
        "total": len(complaints),
        "pending": sum(1 for item in complaints if item.complaint_status == Anomaly.COMPLAINT_PENDING),
        "accepted": sum(1 for item in complaints if item.complaint_status == Anomaly.COMPLAINT_ACCEPTED),
        "in_progress": sum(1 for item in complaints if item.complaint_status == Anomaly.COMPLAINT_IN_PROGRESS),
        "repaired": sum(1 for item in complaints if item.complaint_status == Anomaly.COMPLAINT_COMPLETED),
        "rejected": sum(1 for item in complaints if item.complaint_status == Anomaly.COMPLAINT_REJECTED),
    }
    return render(
        request,
        "anomalies/corporator_dashboard.html",
        {
            "corporator": corporator,
            "can_act": can_act,
            "available_corporators": Corporator.objects.filter(is_active=True).order_by("area", "name") if request.user.is_staff and not can_act else [],
            "complaints": complaints,
            "mapped_complaints": mapped_complaints,
            "recent_feedback": feedback,
            "notifications": notifications,
            "unread_notification_count": notification_owner.notifications.filter(is_read=False).count(),
            "stats": stats,
            "rejection_reason_choices": Anomaly.REJECTION_REASON_CHOICES,
            "complaint_progress_choices": (
                (Anomaly.COMPLAINT_PENDING, "Pending"),
                (Anomaly.COMPLAINT_ACCEPTED, "Accepted"),
                (Anomaly.COMPLAINT_IN_PROGRESS, "In Progress"),
                (Anomaly.COMPLAINT_COMPLETED, "Completed"),
            ),
        },
    )


def corporator_login_view(request):
    if request.user.is_authenticated and current_session_corporator(request):
        return redirect("corporator-dashboard")
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        user_email = str(getattr(user, "email", "") or "").strip()
        corporator = Corporator.objects.filter(is_active=True, email__iexact=user_email).first() if user_email else None
        if not corporator:
            form.add_error(None, "No corporator profile linked to this account")
        else:
            login(request, user)
            request.session["roadguard_login_role"] = "corporator"
            messages.success(request, f"Welcome, {corporator.name}.")
            return redirect("corporator-dashboard")
    return render(request, "anomalies/corporator_login.html", {"form": form})


@login_required
@require_POST
def corporator_logout_view(request):
    logout(request)
    messages.success(request, "Corporator session ended.")
    return redirect("corporator-login")


@login_required
@require_GET
def corporator_notifications_api(request):
    corporator = current_session_corporator(request)
    if not corporator:
        return JsonResponse({"ok": False, "error": "Corporator account required."}, status=403)
    notifications = list(
        request.user.notifications.select_related("related_anomaly").order_by("-created_at")[:8]
    )
    return JsonResponse(
        {
            "ok": True,
            "unread_count": request.user.notifications.filter(is_read=False).count(),
            "notifications": [
                {
                    "id": item.id,
                    "title": item.title,
                    "message": item.message,
                    "level": item.level,
                    "created_at": timezone.localtime(item.created_at).strftime("%Y-%m-%d %H:%M"),
                    "anomaly_id": item.related_anomaly_id,
                }
                for item in notifications
            ],
        }
    )


@staff_member_required
def corporator_create_view(request):
    form = CorporatorForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        corporator = form.save()
        messages.success(request, f"Corporator record created for {corporator.area}.")
        return redirect("corporators")
    return render(request, "anomalies/corporator_form.html", {"form": form, "form_title": "Add Corporator"})


@staff_member_required
def corporator_edit_view(request, corporator_id):
    corporator = get_object_or_404(Corporator, pk=corporator_id)
    form = CorporatorForm(request.POST or None, instance=corporator)
    if request.method == "POST" and form.is_valid():
        corporator = form.save()
        messages.success(request, f"Corporator record updated for {corporator.area}.")
        return redirect("corporators")
    return render(
        request,
        "anomalies/corporator_form.html",
        {"form": form, "form_title": "Edit Corporator", "corporator": corporator},
    )


@staff_member_required
@require_POST
def corporator_delete_view(request, corporator_id):
    corporator = get_object_or_404(Corporator, pk=corporator_id)
    label = str(corporator)
    corporator.delete()
    messages.success(request, f"Deleted {label}.")
    return redirect("corporators")


@staff_member_required
@require_POST
def notify_matched_corporator_view(request, anomaly_id):
    result = dispatch_corporator_notification_now(
        anomaly_id,
        admin_message=request.POST.get("admin_message", "").strip(),
    )
    if result.get("sent"):
        messages.success(request, "Email sent successfully")
    else:
        messages.error(request, f"Email sending failed: {result.get('reason', 'Corporator notification could not be sent.')}")
    return redirect("corporators")


@login_required
@require_POST
def accept_complaint_view(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    corporator = corporator_owns_anomaly(request, anomaly)
    if not corporator:
        raise PermissionDenied("This complaint is not assigned to your corporator account.")
    now = timezone.now()
    anomaly.complaint_status = Anomaly.COMPLAINT_ACCEPTED
    anomaly.assigned_corporator = corporator
    anomaly.accepted_at = anomaly.accepted_at or now
    anomaly.corporator_response_time = anomaly.corporator_response_time or now
    anomaly.rejected_at = None
    anomaly.rejection_reason = ""
    note = request.POST.get("corporator_notes", "").strip()
    if note:
        anomaly.corporator_notes = note
    anomaly.save(update_fields=["complaint_status", "assigned_corporator", "accepted_at", "corporator_response_time", "rejected_at", "rejection_reason", "corporator_notes", "updated_at"])
    notify_complaint_response(anomaly, "Complaint accepted by corporator", "Complaint accepted by corporator")
    messages.success(request, "Complaint accepted by corporator")
    return redirect("corporator-dashboard")


@login_required
@require_POST
def reject_complaint_view(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    corporator = corporator_owns_anomaly(request, anomaly)
    if not corporator:
        raise PermissionDenied("This complaint is not assigned to your corporator account.")
    valid_reasons = {value for value, _label in Anomaly.REJECTION_REASON_CHOICES}
    reason = request.POST.get("rejection_reason", "").strip()
    if reason not in valid_reasons:
        messages.error(request, "Choose a valid rejection reason.")
        return redirect("corporator-dashboard")
    anomaly.complaint_status = Anomaly.COMPLAINT_REJECTED
    anomaly.assigned_corporator = corporator
    anomaly.rejection_reason = reason
    anomaly.rejected_at = timezone.now()
    anomaly.corporator_response_time = anomaly.corporator_response_time or anomaly.rejected_at
    anomaly.corporator_notes = request.POST.get("corporator_notes", "").strip()
    anomaly.save(update_fields=["complaint_status", "assigned_corporator", "rejection_reason", "rejected_at", "corporator_response_time", "corporator_notes", "updated_at"])
    message = f"Complaint rejected: {anomaly.get_rejection_reason_display()}"
    notify_complaint_response(anomaly, "Complaint rejected by corporator", message)
    messages.success(request, message)
    return redirect("corporator-dashboard")


@login_required
@require_POST
def update_corporator_progress_view(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    corporator = corporator_owns_anomaly(request, anomaly)
    if not corporator:
        raise PermissionDenied("This complaint is not assigned to your corporator account.")
    target = request.POST.get("complaint_status", "").strip()
    mapping = {
        Anomaly.COMPLAINT_PENDING: Anomaly.REPAIR_REPORTED,
        Anomaly.COMPLAINT_ACCEPTED: Anomaly.REPAIR_VERIFIED,
        Anomaly.COMPLAINT_IN_PROGRESS: Anomaly.REPAIR_IN_PROGRESS,
        Anomaly.COMPLAINT_COMPLETED: Anomaly.REPAIR_REPAIRED,
    }
    if target not in mapping:
        messages.error(request, "Choose a valid complaint progress status.")
        return redirect("corporator-dashboard")
    expected_completion_date = None
    raw_expected_completion_date = request.POST.get("expected_completion_date", "").strip()
    if raw_expected_completion_date:
        expected_completion_date = parse_date(raw_expected_completion_date)
        if expected_completion_date is None:
            messages.error(request, "Choose a valid expected completion date.")
            return redirect("corporator-dashboard")
    anomaly.assigned_corporator = corporator
    if target == Anomaly.COMPLAINT_ACCEPTED:
        anomaly.accepted_at = anomaly.accepted_at or timezone.now()
    anomaly.save(update_fields=["assigned_corporator", "accepted_at", "updated_at"])
    record_repair_status_update(
        anomaly,
        new_status=mapping[target],
        changed_by=request.user,
        repair_notes=request.POST.get("corporator_notes", "").strip() or anomaly.repair_notes,
        expected_completion_date=expected_completion_date,
        after_repair_photo=request.FILES.get("after_repair_photo"),
    )
    if target == Anomaly.COMPLAINT_ACCEPTED:
        notify_complaint_response(anomaly, "Complaint accepted by corporator", "Complaint accepted by corporator")
    messages.success(request, f"Complaint progress updated to {anomaly.get_complaint_status_display()}.")
    return redirect("corporator-dashboard")


@login_required
@require_POST
def submit_repair_feedback_view(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    if not repair_is_completed(anomaly):
        messages.error(request, "Feedback is available after repair is completed.")
        return redirect("history")

    if RepairFeedback.objects.filter(anomaly=anomaly, user=request.user).exists():
        messages.error(request, "You have already submitted feedback for this repair.")
        return redirect("history")

    try:
        rating = int(request.POST.get("rating", "0"))
    except (TypeError, ValueError):
        rating = 0
    valid_satisfaction = {value for value, _label in RepairFeedback.SATISFACTION_CHOICES}
    satisfaction_status = request.POST.get("satisfaction_status", "").strip()
    if rating < 1 or rating > 5 or satisfaction_status not in valid_satisfaction:
        messages.error(request, "Choose a rating and repair satisfaction status.")
        return redirect("history")

    RepairFeedback.objects.create(
        user=request.user,
        anomaly=anomaly,
        corporator=corporator_for_feedback(anomaly),
        rating=rating,
        comment=request.POST.get("comment", "").strip(),
        satisfaction_status=satisfaction_status,
        proof_image=request.FILES.get("proof_image"),
    )
    messages.success(request, "Thank you for your feedback")
    return redirect("history")


@require_GET
def anomalies_api(request):
    status = request.GET.get("status", "unresolved").strip().lower()
    queryset = Anomaly.objects.all()
    if status == "resolved":
        queryset = queryset.filter(status=Anomaly.FIXED)
    elif status == "map":
        queryset = queryset.filter(
            Q(status__in=[Anomaly.PENDING, Anomaly.VERIFIED])
            | Q(
                anomaly_type=Anomaly.POTHOLE,
                repair_status__in=[Anomaly.REPAIR_REPAIRED, Anomaly.REPAIR_CLOSED],
            )
        )
    elif status == "pending":
        queryset = queryset.filter(status=Anomaly.PENDING)
    elif status == "verified":
        queryset = queryset.filter(status=Anomaly.VERIFIED)
    elif status != "all":
        queryset = queryset.exclude(status=Anomaly.FIXED)
    queryset = queryset.filter(latitude__isnull=False, longitude__isnull=False)
    payload = [serialize_anomaly(anomaly) for anomaly in queryset]
    return JsonResponse({"anomalies": payload})


LOCATION_REQUIRED_SOURCES = {"live", "upload"}
DEMO_LOCATION_VALUES = {"live camera road", "demo city", "uploaded image", "uploaded video", "location pending"}


def clean_location_part(value):
    return str(value or "").strip()


def is_demo_location_part(value):
    return clean_location_part(value).casefold() in DEMO_LOCATION_VALUES


@csrf_exempt
@require_POST
def save_anomaly_api(request):
    if request.user.is_authenticated:
        try:
            profile = request.user.profile
        except ObjectDoesNotExist:
            profile = None
        if profile and profile.is_banned:
            return JsonResponse({"ok": False, "error": "Your account has been banned due to repeated fake reports."}, status=403)
        if profile and profile.is_suspended:
            return JsonResponse({"ok": False, "error": "Your account is temporarily suspended from submitting reports."}, status=403)

    try:
        if request.content_type and "application/json" in request.content_type:
            body = json.loads(request.body.decode("utf-8"))
        else:
            body = request.POST.dict()
            image_file = request.FILES.get("image") or request.FILES.get("annotated_frame")
            if image_file:
                body["image_file"] = image_file
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    source = clean_location_part(body.get("source")).casefold()
    requires_real_location = source in LOCATION_REQUIRED_SOURCES
    location_fields = ("location_text", "location", "address", "road_name", "city", "region")
    if requires_real_location and any(is_demo_location_part(body.get(field)) for field in location_fields):
        return JsonResponse(
            {"ok": False, "error": "Demo/default location cannot be saved. Please attach GPS or enter the real road, city, and area."},
            status=400,
        )

    has_latitude = body.get("latitude") not in ("", None)
    has_longitude = body.get("longitude") not in ("", None)
    if has_latitude != has_longitude:
        return JsonResponse({"ok": False, "error": "Both GPS latitude and longitude are required when saving coordinates."}, status=400)

    latitude = parse_coordinate(body.get("latitude"), -90, 90) if has_latitude else None
    longitude = parse_coordinate(body.get("longitude"), -180, 180) if has_longitude else None
    if (has_latitude and latitude is None) or (has_longitude and longitude is None):
        return JsonResponse({"ok": False, "error": "Invalid GPS latitude or longitude."}, status=400)
    invalid_coordinates_supplied = has_latitude and has_longitude and not coordinates_are_valid(latitude, longitude)
    if invalid_coordinates_supplied:
        has_latitude = False
        has_longitude = False

    location_text = location_text_from_parts(
        body.get("location_text"),
        body.get("location"),
        body.get("address"),
        body.get("road_name"),
        body.get("city"),
        body.get("region"),
    )
    if requires_real_location and not has_latitude and not location_text:
        return JsonResponse({"ok": False, "error": "Location is required before saving this detection. Enter road name, city, and area."}, status=400)

    if not has_latitude and location_text:
        geocoded = geocode_location_text(location_text)
        if geocoded:
            body["latitude"] = str(geocoded["latitude"])
            body["longitude"] = str(geocoded["longitude"])
            has_latitude = True
            has_longitude = True
            sensor_payload = body.get("sensor_payload") or {}
            if not isinstance(sensor_payload, dict):
                sensor_payload = {"raw_sensor_payload": sensor_payload}
            sensor_payload["location_status"] = "geocoded"
            sensor_payload["geocoded_query"] = location_text
            sensor_payload["geocoded_display_name"] = geocoded.get("display_name", "")
            body["sensor_payload"] = sensor_payload
        elif invalid_coordinates_supplied:
            return JsonResponse({"ok": False, "error": "Invalid GPS coordinates and this road/location could not be geocoded."}, status=400)
    elif invalid_coordinates_supplied:
        return JsonResponse({"ok": False, "error": "Invalid GPS coordinates. Please enter a road, area, or city to geocode this report."}, status=400)

    gps_accuracy = positive_float(body.get("gps_accuracy"), None)
    if gps_accuracy is not None and gps_accuracy > 75:
        sensor_payload = body.get("sensor_payload") or {}
        if not isinstance(sensor_payload, dict):
            sensor_payload = {"raw_sensor_payload": sensor_payload}
        sensor_payload["gps_warning"] = "accuracy_low"
        body["sensor_payload"] = sensor_payload
    if not has_latitude:
        if requires_real_location:
            required_manual_parts = [clean_location_part(body.get(field)) for field in ("road_name", "city", "region")]
            if not all(required_manual_parts):
                return JsonResponse({"ok": False, "error": "Enter road name, city, and area before saving this detection."}, status=400)
            body["location_status"] = "manual_location"
            sensor_payload = body.get("sensor_payload") or {}
            if not isinstance(sensor_payload, dict):
                sensor_payload = {"raw_sensor_payload": sensor_payload}
            sensor_payload["location_status"] = "manual_location"
            sensor_payload["manual_location_text"] = location_text
            body["sensor_payload"] = sensor_payload
        else:
            body["location_status"] = "location_pending"
            body["road_name"] = body.get("road_name") or "Location Pending"

    anomaly = apply_live_payload(Anomaly(), body)
    duplicate, duplicate_distance = find_duplicate_anomaly(anomaly) if anomaly.latitude is not None and anomaly.longitude is not None else (None, None)
    if duplicate:
        anomaly = merge_duplicate_anomaly(duplicate, anomaly, duplicate_distance)
        duplicate_payload = {
            "is_duplicate": True,
            "duplicate_of": anomaly.id,
            "duplicate_distance_m": round(duplicate_distance or 0),
        }
    else:
        anomaly.save()
        record_initial_repair_issue(anomaly, changed_by=request.user)
        duplicate_payload = {"is_duplicate": False}

    record_anomaly_image_metadata(anomaly)
    evaluate_fake_report(anomaly, duplicate=duplicate, duplicate_distance=duplicate_distance)
    dispatch_authority_notifications(anomaly)
    update_daily_stats()
    alert_status = dispatch_danger_alerts(anomaly) if is_dangerous_pothole(anomaly) and anomaly.latitude is not None and anomaly.longitude is not None else {
        "whatsapp_sent": False,
        "whatsapp_status": "Skipped because this is not a high-severity pothole.",
        "email_sent": False,
        "email_status": "Skipped because this is not a high-severity pothole.",
        "in_app_alerts": 0,
    }
    return JsonResponse(
        {
            "ok": True,
            "id": anomaly.id,
            "anomaly": serialize_anomaly(anomaly),
            **duplicate_payload,
            **alert_status,
        }
    )


@require_GET
def anomaly_events_api(request):
    def event_stream():
        last_seen_id = 0
        last_event_id = request.GET.get("last_id", "0")
        try:
            last_seen_id = int(last_event_id)
        except (TypeError, ValueError):
            last_seen_id = 0

        while True:
            anomalies = list(Anomaly.objects.exclude(status=Anomaly.FIXED).filter(id__gt=last_seen_id).order_by("id")[:20])
            if anomalies:
                for anomaly in anomalies:
                    last_seen_id = max(last_seen_id, anomaly.id)
                    yield f"id: {anomaly.id}\n"
                    yield "event: anomaly\n"
                    yield f"data: {json.dumps(serialize_anomaly(anomaly))}\n\n"
            else:
                yield "event: heartbeat\n"
                yield "data: keepalive\n\n"
            time.sleep(3)

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


@staff_member_required
@csrf_protect
@require_POST
def resolve_anomaly_api(request, anomaly_id):
    anomaly = get_object_or_404(Anomaly, pk=anomaly_id)
    record_repair_status_update(
        anomaly,
        new_status=Anomaly.REPAIR_CLOSED,
        changed_by=request.user,
    )
    update_daily_stats()
    return JsonResponse({"ok": True, "id": anomaly.id})


@require_GET
def smart_route_api(request):
    anomalies = Anomaly.objects.exclude(status=Anomaly.FIXED)
    payload = [serialize_anomaly(anomaly) for anomaly in anomalies]
    return JsonResponse(
        {
            "anomalies": payload,
            "hotspots": hotspot_analysis(),
            "rules": {
                "severe_avoid_radius_m": 1500,
                "warning_radius_m": 2000,
                "duplicate_radius_m": 180,
            },
        }
    )


@require_GET
def weather_risk_api(request):
    latitude = request.GET.get("lat")
    longitude = request.GET.get("lng")
    if not latitude or not longitude:
        return JsonResponse({"ok": False, "error": "lat and lng are required."}, status=400)
    return JsonResponse({"ok": True, **weather_risk_for_location(latitude, longitude)})


@require_GET
def traffic_api(request):
    route_points = parse_route_points(request.GET.get("route"))
    bbox = None
    raw_bbox = request.GET.get("bbox")
    if raw_bbox:
        try:
            bbox = tuple(float(value) for value in raw_bbox.split(",", 3))
        except (TypeError, ValueError):
            bbox = None
        if bbox and len(bbox) != 4:
            bbox = None

    segments = tomtom_traffic_segments(route_points) if route_points else []
    source = "tomtom" if segments else "estimated"
    if not segments:
        segments = estimated_traffic_segments(route_points, bbox)

    return JsonResponse(
        {
            "ok": True,
            "source": source,
            "refresh_seconds": 60,
            "segments": segments,
        }
    )


@require_GET
def route_cost_api(request):
    distance_m = positive_float(request.GET.get("distance_m"), 0)
    mileage_kmpl = positive_float(request.GET.get("mileage_kmpl"), 16)
    fuel_price = positive_float(request.GET.get("fuel_price"), 105)
    vehicle_type = request.GET.get("vehicle_type", "car").strip().lower()
    distance_km = distance_m / 1000
    fuel_liters = distance_km / mileage_kmpl if mileage_kmpl else 0
    fuel_cost = fuel_liters * fuel_price
    toll_cost, toll_points = estimate_toll_cost(distance_km, vehicle_type)

    return JsonResponse(
        {
            "ok": True,
            "source": "estimated",
            "distance_km": round(distance_km, 2),
            "mileage_kmpl": round(mileage_kmpl, 2),
            "fuel_price": round(fuel_price, 2),
            "fuel_liters": round(fuel_liters, 2),
            "fuel_cost": round(fuel_cost),
            "toll_cost": round(toll_cost),
            "toll_points": toll_points,
            "total_trip_cost": round(fuel_cost + toll_cost),
            "currency": "INR",
        }
    )


@require_GET
def nearby_services_api(request):
    latitude = parse_coordinate(request.GET.get("lat"), -90, 90)
    longitude = parse_coordinate(request.GET.get("lng"), -180, 180)
    service_type = request.GET.get("type", "").strip().lower()
    radius = int(min(12000, positive_float(request.GET.get("radius"), 7000)))

    if latitude is None or longitude is None:
        return JsonResponse({"ok": False, "error": "lat and lng are required."}, status=400)

    query = nearby_service_query(service_type, latitude, longitude, radius)
    if not query:
        return JsonResponse({"ok": False, "error": "Unsupported service type."}, status=400)

    data = None
    endpoints = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]
    for endpoint in endpoints:
        request = Request(
            endpoint,
            data=urlencode({"data": query}).encode("utf-8"),
            headers={"User-Agent": "RoadGuard nearby services proxy", "Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urlopen(request, timeout=12) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except Exception:
            continue

    if data is None:
        return JsonResponse(
            {
                "ok": False,
                "error": "Service API unavailable",
                "places": [],
            },
            status=503,
        )

    places = []
    for item in data.get("elements") or []:
        place = overpass_place_payload(item, service_type, latitude, longitude)
        if place:
            places.append(place)
    places = sorted(places, key=lambda place: place["distance_m"])[:25]

    return JsonResponse(
        {
            "ok": True,
            "service_type": service_type,
            "service_label": service_label(service_type),
            "places": places,
            "message": "No nearby places found" if not places else "",
        }
    )


@require_GET
def hotspot_api(request):
    return JsonResponse({"ok": True, "hotspots": hotspot_analysis()})


@require_GET
def daily_report_preview_api(request):
    context = daily_report_context()
    return JsonResponse({"ok": True, "report": render_daily_report_text(context)})


@staff_member_required
@require_POST
def toggle_history_status(request, anomaly_id):
    try:
        anomaly = Anomaly.objects.get(pk=anomaly_id)
    except Anomaly.DoesNotExist as exc:
        raise Http404 from exc
    new_status = Anomaly.REPAIR_REPORTED if anomaly.status == Anomaly.FIXED else Anomaly.REPAIR_CLOSED
    record_repair_status_update(anomaly, new_status=new_status, changed_by=request.user)
    update_daily_stats()
    return redirect("history")
