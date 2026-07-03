import math
import os
import base64
import json
import mimetypes
import re
import threading
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, EmailMultiAlternatives, send_mail
from django.core.validators import validate_email
from django.db import close_old_connections, transaction
from django.db.models import Count
from django.utils import timezone

from core.models import NotificationAlert
from .models import Anomaly, AuthorityNotificationLog, Corporator, RepairFeedback, RepairStatusUpdate, RoadAuthority


SEVERE_RADIUS_METERS = 180
DUPLICATE_WINDOW_HOURS = 48
FAKE_SCORE_THRESHOLD = 50
AUTHORITY_ALERT_TYPES = {Anomaly.POTHOLE, Anomaly.CRACK, Anomaly.ROAD_DAMAGE}
AUTHORITY_ALERT_SEVERITIES = {Anomaly.MEDIUM, Anomaly.HIGH}
COMPLETED_REPAIR_STATUSES = {Anomaly.REPAIR_REPAIRED, Anomaly.REPAIR_CLOSED}
LOCATION_STOP_WORDS = {
    "area",
    "city",
    "colony",
    "corporator",
    "cross",
    "district",
    "main",
    "near",
    "place",
    "road",
    "street",
    "ward",
}
LOCATION_ALIASES = {
    "hubballi": "hubli",
    "hubli": "hubli",
    "yellapura": "yellapur",
    "yellapur": "yellapur",
}
NEAR_ZERO_COORDINATE = Decimal("0.001")


def notify_admins(title, message, *, anomaly=None):
    users = get_user_model().objects.filter(is_staff=True)
    alerts = [
        NotificationAlert(
            user=user,
            title=title,
            message=message,
            level=NotificationAlert.WARNING,
            related_anomaly=anomaly,
        )
        for user in users
    ]
    if alerts:
        NotificationAlert.objects.bulk_create(alerts)
    return len(alerts)


def haversine_meters(lat1, lon1, lat2, lon2):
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


def normalize_location_token(token):
    token = LOCATION_ALIASES.get(token, token)
    if len(token) > 5 and token.endswith("a"):
        token = token[:-1]
    return LOCATION_ALIASES.get(token, token)


def location_tokens(*parts):
    text = " ".join(str(part or "") for part in parts)
    normalized = re.sub(r"[^a-z0-9]+", " ", text.casefold())
    tokens = set()
    for token in normalized.split():
        token = normalize_location_token(token)
        if len(token) >= 3 and token not in LOCATION_STOP_WORDS:
            tokens.add(token)
    return tokens


def token_matches(first, second):
    if first == second or first in second or second in first:
        return True
    return SequenceMatcher(None, first, second).ratio() >= 0.84


def location_text_matches(anomaly_tokens, corporator_tokens):
    if not anomaly_tokens or not corporator_tokens:
        return False
    return any(token_matches(first, second) for first in anomaly_tokens for second in corporator_tokens)


def decimal_coordinate(value):
    try:
        return Decimal(str(value)).quantize(Decimal("0.000001"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def coordinates_are_valid(latitude, longitude):
    latitude = decimal_coordinate(latitude)
    longitude = decimal_coordinate(longitude)
    if latitude is None or longitude is None:
        return False
    if not (Decimal("-90") <= latitude <= Decimal("90")):
        return False
    if not (Decimal("-180") <= longitude <= Decimal("180")):
        return False
    return not (abs(latitude) < NEAR_ZERO_COORDINATE and abs(longitude) < NEAR_ZERO_COORDINATE)


def location_text_from_parts(*parts):
    seen = set()
    values = []
    for part in parts:
        value = str(part or "").strip()
        key = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        if value and key and key != "location pending" and key not in seen:
            values.append(value)
            seen.add(key)
    return ", ".join(values)


def geocode_location_text(location_text):
    query = str(location_text or "").strip()
    if not query:
        return None

    google_key = os.environ.get("GOOGLE_MAPS_GEOCODING_API_KEY", "").strip() or os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if google_key:
        params = urlencode({"address": query, "key": google_key})
        request = Request(f"https://maps.googleapis.com/maps/api/geocode/json?{params}")
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            result = (payload.get("results") or [None])[0]
            location = ((result or {}).get("geometry") or {}).get("location") or {}
            latitude = decimal_coordinate(location.get("lat"))
            longitude = decimal_coordinate(location.get("lng"))
            if coordinates_are_valid(latitude, longitude):
                return {"latitude": latitude, "longitude": longitude, "display_name": result.get("formatted_address", "")}
        except Exception:
            pass

    params = urlencode({"q": query, "format": "json", "limit": 1, "addressdetails": 1})
    request = Request(
        f"https://nominatim.openstreetmap.org/search?{params}",
        headers={"User-Agent": "RoadGuard anomaly geocoder"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None

    result = (payload or [None])[0]
    if not result:
        return None
    latitude = decimal_coordinate(result.get("lat"))
    longitude = decimal_coordinate(result.get("lon"))
    if not coordinates_are_valid(latitude, longitude):
        return None
    return {"latitude": latitude, "longitude": longitude, "display_name": result.get("display_name", "")}


def existing_file_url(file_field):
    if not file_field or not file_field.name:
        return None
    try:
        if file_field.storage.exists(file_field.name):
            return file_field.url
    except (OSError, ValueError):
        return None
    return None


def serialize_anomaly(anomaly):
    evidence_image = anomaly.evidence_image
    image_url = evidence_image.url if evidence_image else None
    description = anomaly.notes or anomaly.review_notes or ""
    return {
        "id": anomaly.id,
        "type": anomaly.anomaly_type,
        "anomaly_type": anomaly.anomaly_type,
        "type_label": anomaly.get_anomaly_type_display(),
        "latitude": float(anomaly.latitude) if anomaly.latitude is not None else None,
        "longitude": float(anomaly.longitude) if anomaly.longitude is not None else None,
        "location_status": (anomaly.sensor_payload or {}).get("location_status", "gps_attached" if anomaly.latitude is not None and anomaly.longitude is not None else "location_pending"),
        "severity": anomaly.severity,
        "severity_label": anomaly.get_severity_display(),
        "status": anomaly.status,
        "status_label": anomaly.get_status_display(),
        "repair_status": anomaly.repair_status,
        "repair_status_label": anomaly.get_repair_status_display(),
        "assigned_repair_owner": anomaly.assigned_repair_owner,
        "repair_notes": anomaly.repair_notes,
        "expected_completion_date": anomaly.expected_completion_date.isoformat() if anomaly.expected_completion_date else None,
        "before_repair_photo_url": existing_file_url(anomaly.before_repair_photo),
        "after_repair_photo_url": existing_file_url(anomaly.after_repair_photo),
        "confidence": float(anomaly.confidence_score),
        "road_name": anomaly.road_name,
        "city": anomaly.city,
        "description": description,
        "notes": anomaly.notes,
        "detected_at": anomaly.detected_at.strftime("%Y-%m-%d %H:%M"),
        "timestamp": anomaly.detected_at.isoformat(),
        "image": image_url,
        "image_url": image_url,
        "source": anomaly.source,
        "classification_source": anomaly.classification_source,
        "fake_review_status": anomaly.fake_review_status,
        "fake_review_status_label": anomaly.get_fake_review_status_display(),
        "fake_score": anomaly.fake_score,
        "fake_reasons": anomaly.fake_reasons,
    }


def image_file_to_data_url(image_field):
    if not image_field:
        return None
    try:
        content_type = mimetypes.guess_type(image_field.name)[0] or "image/jpeg"
        with image_field.open("rb") as handle:
            payload = base64.b64encode(handle.read()).decode("ascii")
    except (OSError, ValueError):
        return None
    return f"data:{content_type};base64,{payload}"


def analyze_evidence_image(anomaly):
    image_data = image_file_to_data_url(anomaly.annotated_frame)
    if not image_data:
        return {"available": False, "road_detected": None, "detections": []}

    try:
        from detection.ml_utils import FrameProcessor

        result = FrameProcessor().process(image_data)
    except Exception as exc:
        return {"available": False, "error": str(exc), "road_detected": None, "detections": []}

    return {
        "available": True,
        "road_detected": bool(result.get("road_detected")),
        "detections": result.get("detections") or [],
        "road_coverage": result.get("road_coverage"),
        "bottom_coverage": result.get("bottom_coverage"),
        "model": result.get("model"),
    }


def repeated_false_report_count(user):
    if not user or not getattr(user, "is_authenticated", False):
        return 0
    return Anomaly.objects.filter(
        reported_by=user,
        fake_review_status__in=[Anomaly.REVIEW_REJECTED, Anomaly.REVIEW_FAKE],
    ).count()


def evaluate_fake_report(anomaly, *, duplicate=None, duplicate_distance=None):
    reasons = []
    score = 0
    evidence = analyze_evidence_image(anomaly)

    if anomaly.latitude is None or anomaly.longitude is None:
        reasons.append("Invalid GPS location")
        score += 35

    if duplicate:
        reasons.append("Duplicate report")
        score += 20

    if evidence.get("available"):
        detections = evidence.get("detections") or []
        detection_types = {item.get("type") for item in detections}
        if evidence.get("road_detected") is False:
            reasons.append("No road detected")
            score += 45
        elif not detections:
            reasons.append("No anomaly found")
            score += 30
        elif anomaly.anomaly_type not in detection_types:
            reasons.append("Mismatch between image and selected anomaly type")
            score += 25
    elif anomaly.annotated_frame:
        reasons.append("No anomaly found")
        score += 15

    if repeated_false_report_count(anomaly.reported_by) >= 3:
        reasons.append("Repeated false reports by same user")
        score += 30

    score = min(score, 100)
    anomaly.fake_score = score
    anomaly.fake_reasons = reasons
    if score >= FAKE_SCORE_THRESHOLD:
        anomaly.fake_review_status = Anomaly.REVIEW_POSSIBLE_FAKE
    elif anomaly.fake_review_status == Anomaly.REVIEW_POSSIBLE_FAKE:
        anomaly.fake_review_status = Anomaly.REVIEW_CLEAR
    anomaly.save(update_fields=["fake_score", "fake_reasons", "fake_review_status", "updated_at"])

    if anomaly.fake_review_status == Anomaly.REVIEW_POSSIBLE_FAKE:
        notify_admins(
            "Possible fake road report",
            f"Report #{anomaly.id} needs review: {', '.join(reasons) or 'Suspicious report pattern'}.",
            anomaly=anomaly,
        )
    return anomaly


def notify_report_decision(anomaly, title, message, level=NotificationAlert.INFO):
    if not anomaly.reported_by:
        return None
    return NotificationAlert.objects.create(
        user=anomaly.reported_by,
        title=title,
        message=message,
        level=level,
        related_anomaly=anomaly,
    )


def notify_complaint_response(anomaly, title, message):
    notify_report_decision(anomaly, title, message, NotificationAlert.INFO)
    notify_admins(title, f"Complaint #{anomaly.id}: {message}", anomaly=anomaly)


def format_coordinate(value):
    try:
        return f"{Decimal(str(value)):.6f}"
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Anomaly location not available")


def anomaly_location_available(anomaly):
    return coordinates_are_valid(anomaly.latitude, anomaly.longitude)


def google_maps_link(latitude, longitude):
    return f"https://www.google.com/maps?q={format_coordinate(latitude)},{format_coordinate(longitude)}"


def site_absolute_url(path):
    if not path:
        return ""
    base_url = os.environ.get("ROADGUARD_SITE_URL", "").strip().rstrip("/")
    if not base_url:
        base_url = getattr(settings, "SITE_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        return path
    return f"{base_url}{path}" if path.startswith("/") else f"{base_url}/{path}"


def authority_alert_required(anomaly):
    if anomaly.latitude is None or anomaly.longitude is None:
        return False
    if anomaly.severity not in AUTHORITY_ALERT_SEVERITIES:
        return False
    if anomaly.anomaly_type in AUTHORITY_ALERT_TYPES:
        return True
    sensor_payload = anomaly.sensor_payload or {}
    dangerous_flags = {
        str(sensor_payload.get("dangerous") or "").lower(),
        str(sensor_payload.get("risk_level") or "").lower(),
        str(sensor_payload.get("sensor_event") or anomaly.sensor_event or "").lower(),
    }
    return anomaly.severity == Anomaly.HIGH and bool({"true", "dangerous", "high", "severe"} & dangerous_flags)


def find_nearest_road_authority(latitude, longitude):
    best_authority = None
    best_distance = None
    for authority in RoadAuthority.objects.filter(is_active=True):
        distance = haversine_meters(latitude, longitude, authority.latitude, authority.longitude)
        if distance <= authority.coverage_radius_m and (best_distance is None or distance < best_distance):
            best_authority = authority
            best_distance = distance
    if best_authority:
        return best_authority, round(best_distance or 0)
    return None, None


def anomaly_location_tokens(anomaly=None, location_text=""):
    if anomaly is None:
        return location_tokens(location_text)
    sensor_payload = anomaly.sensor_payload or {}
    return location_tokens(
        location_text,
        anomaly.road_name,
        anomaly.city,
        anomaly.region,
        sensor_payload.get("geocoded_display_name", ""),
    )


def anomaly_location_text(anomaly=None, location_text=""):
    if anomaly is None:
        return location_text_from_parts(location_text)
    sensor_payload = anomaly.sensor_payload or {}
    return location_text_from_parts(
        location_text,
        anomaly.road_name,
        anomaly.city,
        anomaly.region,
        sensor_payload.get("geocoded_display_name", ""),
    )


def ensure_anomaly_valid_location(anomaly):
    if coordinates_are_valid(anomaly.latitude, anomaly.longitude):
        return True
    location_text = anomaly_location_text(anomaly)
    geocoded = geocode_location_text(location_text)
    if not geocoded:
        return False

    anomaly.latitude = geocoded["latitude"]
    anomaly.longitude = geocoded["longitude"]
    sensor_payload = dict(anomaly.sensor_payload or {})
    sensor_payload["location_status"] = "geocoded"
    sensor_payload["geocoded_query"] = location_text
    sensor_payload["geocoded_display_name"] = geocoded.get("display_name", "")
    anomaly.sensor_payload = sensor_payload
    if anomaly.pk:
        anomaly.save(update_fields=["latitude", "longitude", "sensor_payload", "updated_at"])
    return True


def corporator_area_tokens(corporator):
    return location_tokens(corporator.area, corporator.name, corporator.notes)


def find_nearest_corporator(latitude, longitude, anomaly=None, location_text=""):
    if anomaly is not None:
        ensure_anomaly_valid_location(anomaly)
        latitude = anomaly.latitude
        longitude = anomaly.longitude

    best_corporator = None
    best_distance = None
    has_valid_coordinates = coordinates_are_valid(latitude, longitude)
    match_tokens = anomaly_location_tokens(anomaly, location_text)
    if not match_tokens and not has_valid_coordinates:
        return None, None

    for corporator in Corporator.objects.filter(is_active=True):
        text_matches = bool(match_tokens) and location_text_matches(match_tokens, corporator_area_tokens(corporator))
        if match_tokens and not text_matches:
            continue

        if not has_valid_coordinates:
            if best_corporator is None:
                best_corporator = corporator
            continue

        distance = haversine_meters(latitude, longitude, corporator.latitude, corporator.longitude)
        if not match_tokens and distance > corporator.coverage_radius_m:
            continue
        if best_distance is None or distance < best_distance:
            best_corporator = corporator
            best_distance = distance
    if best_corporator:
        return best_corporator, round(best_distance) if best_distance is not None else None
    return None, None


def repair_is_completed(anomaly):
    return anomaly.repair_status in COMPLETED_REPAIR_STATUSES


def corporator_for_feedback(anomaly):
    log = (
        AuthorityNotificationLog.objects.filter(
            anomaly=anomaly,
            authority__authority_type=RoadAuthority.CORPORATOR,
        )
        .select_related("authority")
        .order_by("-created_at")
        .first()
    )
    if log and log.authority:
        return log.authority
    corporator, _distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)
    return corporator


def repair_feedback_summary(queryset=None):
    queryset = RepairFeedback.objects.all() if queryset is None else queryset
    total = queryset.count()
    if not total:
        return {"total": 0, "average": 0, "positive": 0, "negative": 0, "partial": 0}
    positive = queryset.filter(satisfaction_status=RepairFeedback.SATISFIED).count()
    partial = queryset.filter(satisfaction_status=RepairFeedback.PARTIALLY_SATISFIED).count()
    negative = queryset.filter(satisfaction_status=RepairFeedback.NOT_SATISFIED).count()
    rating_sum = sum(queryset.values_list("rating", flat=True))
    return {
        "total": total,
        "average": round(rating_sum / total, 1),
        "positive": positive,
        "negative": negative,
        "partial": partial,
    }


def authority_alert_message(anomaly, authority=None):
    location = f"{float(anomaly.latitude):.6f}, {float(anomaly.longitude):.6f}"
    road = anomaly.road_name or anomaly.city or "the reported road"
    maps_url = google_maps_link(anomaly.latitude, anomaly.longitude)
    image_url = site_absolute_url(anomaly.evidence_image.url) if anomaly.evidence_image else "No image attached"
    assigned_to = f"\nAuthority: {authority.name} ({authority.area})" if authority else ""
    return (
        "RoadGuard Alert:\n"
        f"{anomaly.get_severity_display()} {anomaly.get_anomaly_type_display().lower()} detected near {road}.\n"
        f"Location: {location}\n"
        f"Severity: {anomaly.get_severity_display()}\n"
        f"Detected: {timezone.localtime(anomaly.detected_at).strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"View Map: {maps_url}\n"
        f"Evidence: {image_url}"
        f"{assigned_to}"
    )


def corporator_email_message(anomaly, corporator, admin_message=""):
    road = anomaly.road_name or anomaly.city or anomaly.region or "Unknown road/location"
    if anomaly_location_available(anomaly):
        latitude = format_coordinate(anomaly.latitude)
        longitude = format_coordinate(anomaly.longitude)
        maps_url = google_maps_link(anomaly.latitude, anomaly.longitude)
    else:
        latitude = "Not available - matched by road/area text"
        longitude = "Not available - matched by road/area text"
        maps_url = "Not available until valid GPS/geocoding is attached"
    evidence = site_absolute_url(anomaly.evidence_image.url) if anomaly.evidence_image else "No image evidence attached"
    admin_note = str(admin_message or "").strip() or "Please review and take necessary action."
    return (
        "RoadGuard Road Anomaly Alert\n\n"
        f"Corporator name: {corporator.name}\n"
        f"Anomaly type: {anomaly.get_anomaly_type_display()}\n"
        f"Severity level: {anomaly.get_severity_display()}\n"
        f"Road/location name: {road}\n"
        f"Exact detected latitude: {latitude}\n"
        f"Exact detected longitude: {longitude}\n"
        f"Detection date and time: {timezone.localtime(anomaly.detected_at).strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Google Maps location link: {maps_url}\n"
        f"Image evidence: {evidence}\n\n"
        f"Message from admin:\n{admin_note}\n"
    )


def create_authority_log(anomaly, authority, channel, status, recipient="", message="", error_message="", distance_m=None, provider_message_id=""):
    return AuthorityNotificationLog.objects.create(
        anomaly=anomaly,
        authority=authority,
        channel=channel,
        status=status,
        recipient=recipient or "",
        message=message or "",
        error_message=error_message or "",
        distance_m=distance_m,
        sent_latitude=anomaly.latitude if anomaly_location_available(anomaly) else None,
        sent_longitude=anomaly.longitude if anomaly_location_available(anomaly) else None,
        provider_message_id=provider_message_id or "",
        sent_at=timezone.now() if status == AuthorityNotificationLog.SENT else None,
    )


def send_corporator_email_notification(anomaly, corporator, distance_m=None, admin_message=""):
    recipient = str(corporator.email or "").strip()
    try:
        message = corporator_email_message(anomaly, corporator, admin_message)
    except ValueError as exc:
        log = create_authority_log(
            anomaly,
            corporator,
            AuthorityNotificationLog.EMAIL,
            AuthorityNotificationLog.FAILED,
            recipient=recipient,
            error_message=str(exc),
            distance_m=distance_m,
        )
        return False, log
    log = create_authority_log(
        anomaly,
        corporator,
        AuthorityNotificationLog.EMAIL,
        AuthorityNotificationLog.PENDING,
        recipient=recipient,
        message=message,
        distance_m=distance_m,
    )

    try:
        validate_email(recipient)
    except ValidationError:
        log.status = AuthorityNotificationLog.FAILED
        log.error_message = "Invalid corporator email address."
        log.save(update_fields=["status", "error_message"])
        return False, log

    email_backend = getattr(settings, "EMAIL_BACKEND", "")
    if "console" in email_backend.lower():
        log.status = AuthorityNotificationLog.FAILED
        log.error_message = "Console email backend is not allowed for corporator notifications."
        log.save(update_fields=["status", "error_message"])
        return False, log
    from_email = settings.DEFAULT_FROM_EMAIL
    if "roadguard@localhost" in from_email.lower():
        log.status = AuthorityNotificationLog.FAILED
        log.error_message = "DEFAULT_FROM_EMAIL must be a real Gmail sender, not roadguard@localhost."
        log.save(update_fields=["status", "error_message"])
        return False, log
    if "smtp" in email_backend.lower() and settings.EMAIL_HOST == "smtp.gmail.com":
        if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
            log.status = AuthorityNotificationLog.FAILED
            log.error_message = "Gmail SMTP is not configured. Add EMAIL_HOST_USER and a 16-character Gmail App Password in EMAIL_HOST_PASSWORD, then restart the server."
            log.save(update_fields=["status", "error_message"])
            return False, log

    try:
        email = EmailMessage(
            subject="RoadGuard Road Anomaly Alert",
            body=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
        )
        if anomaly.evidence_image:
            try:
                anomaly.evidence_image.open("rb")
                email.attach(
                    anomaly.evidence_image.name.rsplit("/", 1)[-1],
                    anomaly.evidence_image.read(),
                    mimetypes.guess_type(anomaly.evidence_image.name)[0] or "application/octet-stream",
                )
            finally:
                anomaly.evidence_image.close()
        email.send(fail_silently=False)
    except Exception as exc:
        log.status = AuthorityNotificationLog.FAILED
        log.error_message = str(exc)
        log.save(update_fields=["status", "error_message"])
        return False, log

    log.status = AuthorityNotificationLog.SENT
    log.sent_at = timezone.now()
    log.save(update_fields=["status", "sent_at"])
    return True, log


def normalize_whatsapp_number(number):
    number = str(number or "").strip()
    if not number:
        return ""
    return number if number.startswith("whatsapp:") else f"whatsapp:{number}"


def send_authority_whatsapp(anomaly, authority, message, distance_m):
    recipient = normalize_whatsapp_number(authority.whatsapp_number or authority.phone_number)
    if not recipient:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.WHATSAPP, AuthorityNotificationLog.SKIPPED, message=message, error_message="No WhatsApp number configured.", distance_m=distance_m)
        return False
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.environ.get("TWILIO_WHATSAPP_FROM", "").strip()
    if not all([account_sid, auth_token, from_number]):
        create_authority_log(anomaly, authority, AuthorityNotificationLog.WHATSAPP, AuthorityNotificationLog.SKIPPED, recipient=recipient, message=message, error_message="Twilio WhatsApp environment variables are not configured.", distance_m=distance_m)
        return False
    try:
        from twilio.base.exceptions import TwilioException
        from twilio.rest import Client

        sent = Client(account_sid, auth_token).messages.create(from_=from_number, to=recipient, body=message)
        create_authority_log(anomaly, authority, AuthorityNotificationLog.WHATSAPP, AuthorityNotificationLog.SENT, recipient=recipient, message=message, provider_message_id=getattr(sent, "sid", ""), distance_m=distance_m)
        return True
    except (ImportError, TwilioException) as exc:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.WHATSAPP, AuthorityNotificationLog.FAILED, recipient=recipient, message=message, error_message=str(exc), distance_m=distance_m)
        return False


def send_authority_sms(anomaly, authority, message, distance_m):
    recipient = str(authority.phone_number or "").strip()
    if not recipient:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.SMS, AuthorityNotificationLog.SKIPPED, message=message, error_message="No phone number configured.", distance_m=distance_m)
        return False
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.environ.get("TWILIO_SMS_FROM", "").strip()
    if not all([account_sid, auth_token, from_number]):
        create_authority_log(anomaly, authority, AuthorityNotificationLog.SMS, AuthorityNotificationLog.SKIPPED, recipient=recipient, message=message, error_message="Twilio SMS environment variables are not configured.", distance_m=distance_m)
        return False
    try:
        from twilio.base.exceptions import TwilioException
        from twilio.rest import Client

        sent = Client(account_sid, auth_token).messages.create(from_=from_number, to=recipient, body=message)
        create_authority_log(anomaly, authority, AuthorityNotificationLog.SMS, AuthorityNotificationLog.SENT, recipient=recipient, message=message, provider_message_id=getattr(sent, "sid", ""), distance_m=distance_m)
        return True
    except (ImportError, TwilioException) as exc:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.SMS, AuthorityNotificationLog.FAILED, recipient=recipient, message=message, error_message=str(exc), distance_m=distance_m)
        return False


def send_authority_email(anomaly, authority, message, distance_m):
    recipient = str(authority.email or "").strip()
    if not recipient:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.EMAIL, AuthorityNotificationLog.SKIPPED, message=message, error_message="No email configured.", distance_m=distance_m)
        return False
    try:
        email = EmailMultiAlternatives(
            subject=f"RoadGuard alert: {anomaly.get_severity_display()} {anomaly.get_anomaly_type_display()}",
            body=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
        )
        if anomaly.evidence_image:
            try:
                anomaly.evidence_image.open("rb")
                email.attach(anomaly.evidence_image.name.rsplit("/", 1)[-1], anomaly.evidence_image.read(), mimetypes.guess_type(anomaly.evidence_image.name)[0] or "application/octet-stream")
            finally:
                anomaly.evidence_image.close()
        email.send(fail_silently=False)
        create_authority_log(anomaly, authority, AuthorityNotificationLog.EMAIL, AuthorityNotificationLog.SENT, recipient=recipient, message=message, distance_m=distance_m)
        return True
    except Exception as exc:
        create_authority_log(anomaly, authority, AuthorityNotificationLog.EMAIL, AuthorityNotificationLog.FAILED, recipient=recipient, message=message, error_message=str(exc), distance_m=distance_m)
        return False


def create_authority_dashboard_alert(anomaly, authority, message, distance_m):
    alert_count = notify_admins(
        "Nearby authority notified" if authority else "No nearby road authority found",
        message,
        anomaly=anomaly,
    )
    create_authority_log(
        anomaly,
        authority,
        AuthorityNotificationLog.DASHBOARD,
        AuthorityNotificationLog.SENT if alert_count else AuthorityNotificationLog.SKIPPED,
        recipient=f"{alert_count} staff user(s)" if alert_count else "",
        message=message,
        distance_m=distance_m,
        error_message="" if alert_count else "No staff users found for dashboard alert.",
    )
    return alert_count


def dispatch_authority_notifications_now(anomaly_id):
    close_old_connections()
    try:
        anomaly = Anomaly.objects.get(pk=anomaly_id)
    except Anomaly.DoesNotExist:
        return {"sent": False, "reason": "Anomaly not found."}
    if not authority_alert_required(anomaly):
        return {"sent": False, "reason": "Skipped because anomaly is not medium/high authority alert material."}
    if AuthorityNotificationLog.objects.filter(anomaly=anomaly).exists():
        return {"sent": False, "reason": "Skipped because authority notification was already logged for this anomaly."}
    authority, distance_m = find_nearest_road_authority(anomaly.latitude, anomaly.longitude)
    if not authority:
        message = authority_alert_message(anomaly)
        create_authority_dashboard_alert(anomaly, None, f"No active corporator/authority coverage found.\n\n{message}", None)
        return {"sent": False, "reason": "No active authority found for this location."}
    message = authority_alert_message(anomaly, authority)
    send_authority_whatsapp(anomaly, authority, message, distance_m)
    send_authority_sms(anomaly, authority, message, distance_m)
    send_authority_email(anomaly, authority, message, distance_m)
    create_authority_dashboard_alert(anomaly, authority, message, distance_m)
    return {"sent": True, "authority_id": authority.id, "distance_m": distance_m}


def dispatch_corporator_notification_now(anomaly_id, admin_message=""):
    close_old_connections()
    try:
        anomaly = Anomaly.objects.get(pk=anomaly_id)
    except Anomaly.DoesNotExist:
        return {"sent": False, "reason": "Anomaly not found."}
    corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)
    if not corporator:
        message = authority_alert_message(anomaly) if anomaly_location_available(anomaly) else anomaly_location_text(anomaly)
        create_authority_dashboard_alert(anomaly, None, f"No active corporator coverage found.\n\n{message}", None)
        return {"sent": False, "reason": "No corporator assigned for this area"}
    if anomaly.assigned_corporator_id != corporator.id:
        anomaly.assigned_corporator = corporator
        anomaly.save(update_fields=["assigned_corporator", "updated_at"])
    if corporator.login_user:
        NotificationAlert.objects.create(
            user=corporator.login_user,
            title="New complaint assigned",
            message=f"Complaint #{anomaly.id} near {anomaly.road_name or anomaly.city or 'your area'} has been assigned to you.",
            level=NotificationAlert.INFO,
            related_anomaly=anomaly,
        )

    sent, log = send_corporator_email_notification(anomaly, corporator, distance_m, admin_message)
    if sent:
        return {"sent": True, "corporator_id": corporator.id, "distance_m": distance_m, "log_id": log.id}
    return {
        "sent": False,
        "reason": log.error_message or "Email sending failed.",
        "corporator_id": corporator.id,
        "distance_m": distance_m,
        "log_id": log.id,
    }


def dispatch_authority_notifications(anomaly):
    if not authority_alert_required(anomaly):
        return None

    def run_dispatch():
        if os.environ.get("ROADGUARD_AUTHORITY_ALERT_ASYNC", "").strip().lower() in {"1", "true", "yes"}:
            threading.Thread(target=dispatch_authority_notifications_now, args=(anomaly.id,), daemon=True).start()
        else:
            dispatch_authority_notifications_now(anomaly.id)

    transaction.on_commit(run_dispatch)
    return True


def record_repair_status_update(
    anomaly,
    *,
    new_status,
    changed_by=None,
    assigned_repair_owner=None,
    repair_notes=None,
    expected_completion_date=None,
    before_repair_photo=None,
    after_repair_photo=None,
):
    previous_status = anomaly.repair_status
    previous_issue_status = anomaly.status
    now = timezone.now()
    anomaly.repair_status = new_status
    if assigned_repair_owner is not None:
        anomaly.assigned_repair_owner = assigned_repair_owner
    if repair_notes is not None:
        anomaly.repair_notes = repair_notes
    if expected_completion_date is not None:
        anomaly.expected_completion_date = expected_completion_date
    if before_repair_photo:
        anomaly.before_repair_photo = before_repair_photo
    if after_repair_photo:
        anomaly.after_repair_photo = after_repair_photo
        anomaly.is_verified = True

    if new_status == Anomaly.REPAIR_REPORTED:
        anomaly.status = Anomaly.PENDING
        anomaly.is_verified = False
        anomaly.verified_at = None
        anomaly.fixed_at = None
        anomaly.complaint_status = Anomaly.COMPLAINT_PENDING
    elif new_status in {Anomaly.REPAIR_VERIFIED, Anomaly.REPAIR_IN_PROGRESS}:
        anomaly.status = Anomaly.VERIFIED
        anomaly.is_verified = True
        anomaly.verified_at = anomaly.verified_at or now
        anomaly.fixed_at = None
        if new_status == Anomaly.REPAIR_IN_PROGRESS:
            anomaly.complaint_status = Anomaly.COMPLAINT_IN_PROGRESS
        elif anomaly.complaint_status == Anomaly.COMPLAINT_PENDING:
            anomaly.complaint_status = Anomaly.COMPLAINT_ACCEPTED
        anomaly.accepted_at = anomaly.accepted_at or now
        anomaly.corporator_response_time = anomaly.corporator_response_time or now
    elif new_status in {Anomaly.REPAIR_REPAIRED, Anomaly.REPAIR_CLOSED}:
        anomaly.status = Anomaly.FIXED
        anomaly.is_verified = True
        anomaly.verified_at = anomaly.verified_at or now
        anomaly.fixed_at = anomaly.fixed_at or now
        anomaly.complaint_status = Anomaly.COMPLAINT_COMPLETED
        anomaly.accepted_at = anomaly.accepted_at or now
        anomaly.corporator_response_time = anomaly.corporator_response_time or now

    anomaly.repair_status_updated_at = now
    anomaly.save(
        update_fields=[
            "status",
            "repair_status",
            "complaint_status",
            "accepted_at",
            "corporator_response_time",
            "assigned_repair_owner",
            "repair_notes",
            "expected_completion_date",
            "before_repair_photo",
            "after_repair_photo",
            "is_verified",
            "verified_at",
            "fixed_at",
            "repair_status_updated_at",
            "updated_at",
        ]
    )
    update = RepairStatusUpdate.objects.create(
        anomaly=anomaly,
        previous_status=previous_status,
        new_status=new_status,
        assigned_repair_owner=anomaly.assigned_repair_owner,
        repair_notes=anomaly.repair_notes,
        expected_completion_date=anomaly.expected_completion_date,
        before_repair_photo=anomaly.before_repair_photo,
        after_repair_photo=anomaly.after_repair_photo,
        changed_by=changed_by if getattr(changed_by, "is_authenticated", False) else None,
    )
    if anomaly.reported_by and (previous_status != new_status or previous_issue_status != anomaly.status):
        resolved = new_status in {Anomaly.REPAIR_REPAIRED, Anomaly.REPAIR_CLOSED}
        started = new_status == Anomaly.REPAIR_IN_PROGRESS
        title = (
            f"Repair completed for {anomaly.road_name}" if resolved and anomaly.road_name else
            "Repair completed" if resolved else
            f"Repair started for {anomaly.road_name}" if started and anomaly.road_name else
            "Repair started" if started else
            "Repair status updated"
        )
        NotificationAlert.objects.create(
            user=anomaly.reported_by,
            title=title,
            message=(
                f"Your {anomaly.get_anomaly_type_display().lower()} report near "
                f"{anomaly.road_name or 'the selected location'} is now "
                f"{anomaly.get_repair_status_display()}."
            ),
            level=NotificationAlert.SUCCESS if resolved else NotificationAlert.INFO,
            related_anomaly=anomaly,
        )
    from .utils import update_daily_stats

    update_daily_stats(timezone.localtime(anomaly.detected_at).date())
    return update


def record_initial_repair_issue(anomaly, *, changed_by=None):
    if anomaly.anomaly_type != Anomaly.POTHOLE or anomaly.repair_updates.exists():
        return None
    return RepairStatusUpdate.objects.create(
        anomaly=anomaly,
        previous_status="",
        new_status=Anomaly.REPAIR_REPORTED,
        assigned_repair_owner=anomaly.assigned_repair_owner,
        repair_notes=anomaly.repair_notes,
        expected_completion_date=anomaly.expected_completion_date,
        before_repair_photo=anomaly.before_repair_photo,
        after_repair_photo=anomaly.after_repair_photo,
        changed_by=changed_by if getattr(changed_by, "is_authenticated", False) else None,
    )


def is_dangerous_pothole(anomaly):
    return anomaly.anomaly_type == Anomaly.POTHOLE and anomaly.severity == Anomaly.HIGH


def alert_message(anomaly):
    location = (
        f"{float(anomaly.latitude):.6f}, {float(anomaly.longitude):.6f}"
        if anomaly.latitude is not None and anomaly.longitude is not None
        else "Location Pending"
    )
    return (
        f"RoadGuard alert: Dangerous pothole detected.\n"
        f"Severity: {anomaly.get_severity_display()}\n"
        f"Confidence: {float(anomaly.confidence_score) * 100:.0f}%\n"
        f"Location: {location}\n"
        f"Road: {anomaly.road_name or 'Unknown road'}\n"
        f"City: {anomaly.city or 'Unknown city'}\n"
        f"Detected at: {anomaly.detected_at.strftime('%Y-%m-%d %H:%M:%S')}"
    )


def send_pothole_whatsapp_notification(anomaly):
    if not is_dangerous_pothole(anomaly):
        return False, "Skipped because this is not a high-severity pothole."

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.environ.get("TWILIO_WHATSAPP_FROM", "").strip()
    to_number = os.environ.get("ADMIN_WHATSAPP_TO", "").strip()

    if not all([account_sid, auth_token, from_number, to_number]):
        return False, "Twilio WhatsApp environment variables are not fully configured."

    try:
        from twilio.base.exceptions import TwilioException
        from twilio.rest import Client
    except ImportError:
        return False, "Twilio package is not installed."

    try:
        client = Client(account_sid, auth_token)
        client.messages.create(from_=from_number, to=to_number, body=alert_message(anomaly))
    except TwilioException as exc:
        return False, str(exc)

    return True, "WhatsApp notification sent."


def send_danger_email_alert(anomaly):
    if not is_dangerous_pothole(anomaly):
        return False, "Skipped because this is not a high-severity pothole."

    configured_recipients = [
        email.strip()
        for email in os.environ.get("ROADGUARD_ALERT_EMAILS", "").split(",")
        if email.strip()
    ]
    user_recipients = list(
        get_user_model()
        .objects.filter(email__gt="", profile__wants_email_alerts=True)
        .values_list("email", flat=True)
    )
    recipients = sorted(set(configured_recipients + user_recipients))
    if not recipients:
        return False, "No email alert recipients configured."

    send_mail(
        subject="RoadGuard dangerous pothole alert",
        message=alert_message(anomaly),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=recipients,
        fail_silently=False,
    )
    return True, f"Email alert sent to {len(recipients)} recipient(s)."


def create_in_app_danger_alerts(anomaly):
    if not is_dangerous_pothole(anomaly):
        return 0

    users = get_user_model().objects.all()
    alerts = [
        NotificationAlert(
            user=user,
            title="Dangerous pothole reported",
            message=(
                f"High-severity pothole near {anomaly.road_name or 'an unknown road'}"
                f"{', ' + anomaly.city if anomaly.city else ''}."
            ),
            level=NotificationAlert.WARNING,
            related_anomaly=anomaly,
        )
        for user in users
    ]
    if alerts:
        NotificationAlert.objects.bulk_create(alerts)
    return len(alerts)


def dispatch_danger_alerts(anomaly):
    whatsapp_sent, whatsapp_status = send_pothole_whatsapp_notification(anomaly)
    try:
        email_sent, email_status = send_danger_email_alert(anomaly)
    except Exception as exc:
        email_sent, email_status = False, str(exc)
    in_app_count = create_in_app_danger_alerts(anomaly)
    return {
        "whatsapp_sent": whatsapp_sent,
        "whatsapp_status": whatsapp_status,
        "email_sent": email_sent,
        "email_status": email_status,
        "in_app_alerts": in_app_count,
    }


def find_duplicate_anomaly(candidate):
    if candidate.latitude is None or candidate.longitude is None:
        return None, None
    lat = float(candidate.latitude)
    lng = float(candidate.longitude)
    cutoff = timezone.now() - timedelta(hours=DUPLICATE_WINDOW_HOURS)
    nearby = Anomaly.objects.exclude(status=Anomaly.FIXED).filter(
        anomaly_type=candidate.anomaly_type,
        detected_at__gte=cutoff,
        latitude__gte=lat - 0.003,
        latitude__lte=lat + 0.003,
        longitude__gte=lng - 0.003,
        longitude__lte=lng + 0.003,
    )
    best = None
    best_distance = None
    for anomaly in nearby:
        distance = haversine_meters(lat, lng, anomaly.latitude, anomaly.longitude)
        if distance <= SEVERE_RADIUS_METERS and (best_distance is None or distance < best_distance):
            best = anomaly
            best_distance = distance
    return best, best_distance


def merge_duplicate_anomaly(existing, incoming, distance_meters=None):
    severity_rank = {Anomaly.LOW: 1, Anomaly.MEDIUM: 2, Anomaly.HIGH: 3}
    if severity_rank[incoming.severity] > severity_rank[existing.severity]:
        existing.severity = incoming.severity
    existing.confidence_score = max(existing.confidence_score, incoming.confidence_score)
    existing.vehicle_speed = incoming.vehicle_speed or existing.vehicle_speed
    existing.impact_score = incoming.impact_score or existing.impact_score
    existing.heading = incoming.heading or existing.heading
    if incoming.annotated_frame and not existing.annotated_frame:
        existing.annotated_frame = incoming.annotated_frame
    existing.detected_at = max(existing.detected_at, incoming.detected_at)
    existing.updated_at = timezone.now()
    existing.review_notes = (
        f"{existing.review_notes}\n" if existing.review_notes else ""
    ) + f"Auto-merged duplicate report within {distance_meters or 0:.0f} m at {timezone.now():%Y-%m-%d %H:%M}."
    existing.save(
        update_fields=[
            "severity",
            "confidence_score",
            "vehicle_speed",
            "impact_score",
            "heading",
            "annotated_frame",
            "detected_at",
            "review_notes",
            "updated_at",
        ]
    )
    return existing


def hotspot_analysis(days=30):
    cutoff = timezone.now() - timedelta(days=days)
    active = Anomaly.objects.filter(
        detected_at__gte=cutoff,
        latitude__isnull=False,
        longitude__isnull=False,
    ).exclude(status=Anomaly.FIXED)
    buckets = defaultdict(lambda: {"total": 0, "high": 0, "potholes": 0, "lat": 0.0, "lng": 0.0, "roads": set(), "cities": set()})

    for anomaly in active:
        key = (
            anomaly.city.strip().lower() or "unknown",
            round(float(anomaly.latitude), 2),
            round(float(anomaly.longitude), 2),
        )
        bucket = buckets[key]
        bucket["total"] += 1
        bucket["high"] += 1 if anomaly.severity == Anomaly.HIGH else 0
        bucket["potholes"] += 1 if anomaly.anomaly_type == Anomaly.POTHOLE else 0
        bucket["lat"] += float(anomaly.latitude)
        bucket["lng"] += float(anomaly.longitude)
        if anomaly.road_name:
            bucket["roads"].add(anomaly.road_name)
        if anomaly.city:
            bucket["cities"].add(anomaly.city)

    results = []
    for bucket in buckets.values():
        score = bucket["total"] * 10 + bucket["high"] * 14 + bucket["potholes"] * 5
        if bucket["total"] < 2 and score < 25:
            continue
        results.append(
            {
                "latitude": bucket["lat"] / bucket["total"],
                "longitude": bucket["lng"] / bucket["total"],
                "total": bucket["total"],
                "high": bucket["high"],
                "risk_score": score,
                "label": next(iter(bucket["roads"]), None) or next(iter(bucket["cities"]), "Predicted hotspot"),
                "prediction": "Likely recurring hazard zone" if score >= 45 else "Watch zone",
            }
        )

    return sorted(results, key=lambda item: item["risk_score"], reverse=True)[:12]


def weather_risk_for_location(latitude, longitude):
    params = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": "precipitation,rain,weather_code,wind_speed_10m,visibility",
            "hourly": "precipitation_probability,precipitation,rain,weather_code,visibility",
            "forecast_days": 1,
            "timezone": "auto",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    try:
        with urlopen(url, timeout=4) as response:
            import json

            data = json.loads(response.read().decode("utf-8"))
        current = data.get("current", {})
        rain = float(current.get("rain") or current.get("precipitation") or 0)
        wind = float(current.get("wind_speed_10m") or 0)
        weather_code = int(current.get("weather_code") or 0)
        visibility = float(current.get("visibility") or 10000)
        hourly = data.get("hourly", {})
        next_rain = [
            float(value or 0)
            for value in (hourly.get("rain") or hourly.get("precipitation") or [])[:6]
        ]
        next_probability = [
            int(value or 0)
            for value in (hourly.get("precipitation_probability") or [])[:6]
        ]
    except Exception:
        return {
            "available": False,
            "risk": "unknown",
            "score": 0,
            "summary": "Live weather is unavailable. Road risk is based on anomaly severity only.",
            "alerts": [],
            "avoid_road_types": [],
        }

    score = 0
    alerts = []
    avoid_road_types = []
    if rain >= 5:
        score += 45
        alerts.append({"type": "rain", "level": "high", "message": "Heavy rain may hide potholes and increase braking distance."})
    elif rain > 0:
        score += 25
        alerts.append({"type": "rain", "level": "medium", "message": "Wet roads can make cracks, humps, and potholes harder to see."})
    if wind >= 35:
        score += 20
        alerts.append({"type": "storm", "level": "medium", "message": "Strong wind can make two-wheelers and high-speed travel unstable."})
    if weather_code in {95, 96, 99}:
        score += 40
        alerts.append({"type": "storm", "level": "high", "message": "Thunderstorm conditions detected. Prefer major roads and avoid exposed stretches."})
    if weather_code in {45, 48} or visibility < 1000:
        score += 30
        alerts.append({"type": "fog", "level": "high" if visibility < 500 else "medium", "message": "Low visibility or fog detected. Slow down near anomaly markers."})
    if rain >= 12 or any(value >= 10 for value in next_rain) or any(value >= 85 for value in next_probability):
        score += 35
        alerts.append({"type": "flood", "level": "high", "message": "Flooding or waterlogging risk is elevated. Avoid low-lying and underpass roads."})
        avoid_road_types.extend(["underpass", "low-lying road", "flood-prone shortcut"])

    if score >= 45:
        risk = "high"
        summary = "Weather may hide road damage, reduce visibility, or create waterlogging risk."
    elif score >= 20:
        risk = "medium"
        summary = "Wet weather can make damaged road sections harder to see."
    else:
        risk = "low"
        summary = "Weather is not adding major road risk right now."

    if not alerts:
        alerts.append({"type": "clear", "level": "low", "message": "No rain, storm, flood, or fog alert is active for this point."})

    return {
        "available": True,
        "risk": risk,
        "score": score,
        "rain_mm": rain,
        "wind_kmh": wind,
        "weather_code": weather_code,
        "visibility_m": visibility,
        "alerts": alerts,
        "avoid_road_types": sorted(set(avoid_road_types)),
        "summary": summary,
    }


def daily_report_context(target_date=None):
    target_date = target_date or timezone.localdate()
    queryset = Anomaly.objects.filter(detected_at__date=target_date)
    severe = queryset.filter(severity=Anomaly.HIGH)
    fixed = queryset.filter(status=Anomaly.FIXED)
    by_type = list(queryset.values("anomaly_type").annotate(total=Count("id")).order_by("anomaly_type"))
    top_cities = list(queryset.values("city").annotate(total=Count("id")).order_by("-total")[:5])
    return {
        "date": target_date,
        "total": queryset.count(),
        "severe": severe.count(),
        "fixed": fixed.count(),
        "by_type": by_type,
        "top_cities": top_cities,
        "hotspots": hotspot_analysis(days=7)[:5],
    }


def render_daily_report_text(context):
    type_lines = ", ".join(f"{row['anomaly_type']}: {row['total']}" for row in context["by_type"]) or "none"
    city_lines = ", ".join(f"{row['city'] or 'Unknown'}: {row['total']}" for row in context["top_cities"]) or "none"
    hotspot_lines = "\n".join(
        f"- {item['label']}: score {item['risk_score']} ({item['total']} active reports)"
        for item in context["hotspots"]
    ) or "- No active hotspots"
    return (
        f"RoadGuard daily report for {context['date']}\n\n"
        f"Total reports: {context['total']}\n"
        f"High-severity reports: {context['severe']}\n"
        f"Resolved today: {context['fixed']}\n"
        f"By type: {type_lines}\n"
        f"Top cities: {city_lines}\n\n"
        f"Predictive hotspots:\n{hotspot_lines}\n"
    )
