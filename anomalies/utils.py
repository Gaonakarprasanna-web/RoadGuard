import csv
from io import BytesIO
from base64 import b64decode
from binascii import Error as BinasciiError
from datetime import timedelta
from decimal import Decimal
from random import Random
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db.models import Count
from django.http import HttpResponse
from django.utils import dateparse
from django.utils import timezone

from dashboard.models import DailyStats

from .models import Anomaly


TYPE_ALIAS_MAP = {
    "pothole": Anomaly.POTHOLE,
    "pit": Anomaly.POTHOLE,
    "road_hump": Anomaly.HUMP,
    "hump": Anomaly.HUMP,
    "speed_breaker": Anomaly.HUMP,
    "speedbreaker": Anomaly.HUMP,
    "crack": Anomaly.CRACK,
    "surface_crack": Anomaly.CRACK,
    "road_damage": Anomaly.ROAD_DAMAGE,
    "damage": Anomaly.ROAD_DAMAGE,
    "road_defect": Anomaly.ROAD_DAMAGE,
}


def parse_decimal(value, default=None):
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value))
    except Exception:
        return default


def normalize_anomaly_type(raw_value, sensor_event=""):
    value = str(raw_value or "").strip().lower().replace(" ", "_")
    sensor_value = str(sensor_event or "").strip().lower().replace(" ", "_")
    if value in TYPE_ALIAS_MAP:
        return TYPE_ALIAS_MAP[value]
    if "crack" in sensor_value:
        return Anomaly.CRACK
    if "hump" in sensor_value or "breaker" in sensor_value:
        return Anomaly.HUMP
    return Anomaly.POTHOLE


def classify_severity(anomaly_type, confidence_score, impact_score=None, vehicle_speed=None):
    score = Decimal("0")
    confidence_score = parse_decimal(confidence_score, Decimal("0.70"))
    impact_score = parse_decimal(impact_score, Decimal("0"))
    vehicle_speed = parse_decimal(vehicle_speed, Decimal("0"))

    score += confidence_score * Decimal("65")
    score += min(impact_score, Decimal("12")) * Decimal("2.5")
    score += min(vehicle_speed, Decimal("90")) * Decimal("0.25")

    type_bonus = {
        Anomaly.POTHOLE: Decimal("8"),
        Anomaly.HUMP: Decimal("4"),
        Anomaly.CRACK: Decimal("2"),
    }
    score += type_bonus.get(anomaly_type, Decimal("0"))

    if score >= Decimal("85"):
        return Anomaly.HIGH
    if score >= Decimal("55"):
        return Anomaly.MEDIUM
    return Anomaly.LOW


def parse_detected_at(value):
    if not value:
        return timezone.now()
    parsed = dateparse.parse_datetime(value)
    if parsed is None:
        return timezone.now()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def decode_base64_file(data_url):
    if not data_url:
        return None
    header = ""
    payload = data_url
    if "," in data_url:
        header, payload = data_url.split(",", 1)
    extension = "jpg"
    if "png" in header:
        extension = "png"
    try:
        decoded = b64decode(payload)
    except (ValueError, BinasciiError):
        return None
    return ContentFile(decoded, name=f"anomaly-{uuid4().hex}.{extension}")


def apply_live_payload(anomaly, payload):
    sensor_event = payload.get("sensor_event", "")
    anomaly_type = normalize_anomaly_type(payload.get("anomaly_type"), sensor_event=sensor_event)
    confidence_score = parse_decimal(payload.get("confidence_score"), Decimal("0.82"))
    impact_score = parse_decimal(payload.get("impact_score"))
    vehicle_speed = parse_decimal(payload.get("vehicle_speed"))
    severity = payload.get("severity") if payload.get("severity") in dict(Anomaly.SEVERITY_CHOICES) else None
    if not severity:
        severity = classify_severity(anomaly_type, confidence_score, impact_score, vehicle_speed)

    anomaly.anomaly_type = anomaly_type
    anomaly.latitude = parse_decimal(payload.get("latitude"))
    anomaly.longitude = parse_decimal(payload.get("longitude"))
    anomaly.confidence_score = confidence_score
    anomaly.severity = severity
    anomaly.status = payload.get("status") if payload.get("status") in dict(Anomaly.STATUS_CHOICES) else Anomaly.PENDING
    anomaly.road_name = payload.get("road_name", "")
    anomaly.city = payload.get("city", "")
    anomaly.region = payload.get("region", "")
    anomaly.vehicle_speed = vehicle_speed
    anomaly.impact_score = impact_score
    anomaly.heading = parse_decimal(payload.get("heading"))
    anomaly.source = payload.get("source", "mobile_app")
    anomaly.device_id = payload.get("device_id", "")
    anomaly.sensor_event = sensor_event
    anomaly.lane_direction = payload.get("lane_direction", "")
    anomaly.notes = payload.get("notes", "")
    anomaly.review_notes = payload.get("review_notes", "")
    sensor_payload = payload.get("sensor_payload") or {}
    if not isinstance(sensor_payload, dict):
        sensor_payload = {"raw_sensor_payload": sensor_payload}
    location_status = payload.get("location_status") or sensor_payload.get("location_status")
    if anomaly.latitude is None or anomaly.longitude is None or location_status == "location_pending":
        sensor_payload["location_status"] = location_status if location_status in {"manual_location", "manual_coordinates"} else "location_pending"
    if payload.get("session_id"):
        sensor_payload["tracking_session_id"] = payload.get("session_id")
    if payload.get("gps_accuracy") not in (None, ""):
        sensor_payload["gps_accuracy"] = str(payload.get("gps_accuracy"))
    anomaly.sensor_payload = sensor_payload
    anomaly.detected_at = parse_detected_at(payload.get("detected_at"))
    anomaly.classification_source = payload.get("classification_source", "rule_engine")
    anomaly.is_verified = anomaly.status == Anomaly.VERIFIED
    anomaly.verified_at = anomaly.detected_at if anomaly.status == Anomaly.VERIFIED else None
    anomaly.fixed_at = anomaly.detected_at if anomaly.status == Anomaly.FIXED else None

    image_file = decode_base64_file(payload.get("image"))
    if image_file:
        anomaly.annotated_frame.save(image_file.name, image_file, save=False)
        anomaly.image = anomaly.annotated_frame.name
    elif payload.get("image_file"):
        anomaly.annotated_frame = payload["image_file"]

    return anomaly


def anomaly_image_metadata(anomaly):
    return {
        "anomaly_id": anomaly.id,
        "gps_latitude": str(anomaly.latitude),
        "gps_longitude": str(anomaly.longitude),
        "timestamp": anomaly.detected_at.isoformat(),
        "anomaly_type": anomaly.anomaly_type,
        "severity": anomaly.severity,
        "repair_status": anomaly.repair_status,
        "image_field": "image" if anomaly.image else "annotated_frame" if anomaly.annotated_frame else "",
        "image_url": anomaly.image.url if anomaly.image else anomaly.annotated_frame.url if anomaly.annotated_frame else "",
    }


def record_anomaly_image_metadata(anomaly):
    if not anomaly.id or not (anomaly.image or anomaly.annotated_frame):
        return anomaly
    sensor_payload = dict(anomaly.sensor_payload or {})
    sensor_payload["image_evidence"] = anomaly_image_metadata(anomaly)
    anomaly.sensor_payload = sensor_payload
    anomaly.save(update_fields=["sensor_payload", "updated_at"])
    return anomaly


def update_daily_stats(target_date=None):
    target_date = target_date or timezone.localdate()
    DailyStats.objects.filter(date=target_date).delete()

    rows = (
        Anomaly.objects.filter(detected_at__date=target_date)
        .values("anomaly_type", "status")
        .annotate(total=Count("id"))
    )
    stats = [
        DailyStats(
            date=target_date,
            anomaly_type=row["anomaly_type"],
            is_resolved=row["status"] == Anomaly.FIXED,
            total_count=row["total"],
        )
        for row in rows
    ]
    if stats:
        DailyStats.objects.bulk_create(stats)


def build_history_csv(queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="anomaly_history.csv"'
    writer = csv.writer(response)
    writer.writerow(
        [
            "ID",
            "Type",
            "Severity",
            "Status",
            "Repair Status",
            "Repair Owner",
            "Expected Completion",
            "Road Name",
            "City",
            "Region",
            "Latitude",
            "Longitude",
            "Confidence",
            "Vehicle Speed",
            "Impact Score",
            "Detected At",
        ]
    )
    for anomaly in queryset:
        writer.writerow(
            [
                anomaly.id,
                anomaly.anomaly_type,
                anomaly.severity,
                anomaly.status,
                anomaly.get_repair_status_display(),
                anomaly.assigned_repair_owner,
                anomaly.expected_completion_date or "",
                anomaly.road_name,
                anomaly.city,
                anomaly.region,
                anomaly.latitude,
                anomaly.longitude,
                anomaly.confidence_score,
                anomaly.vehicle_speed,
                anomaly.impact_score,
                anomaly.detected_at.strftime("%Y-%m-%d %H:%M"),
            ]
        )
    return response


def build_history_excel(queryset):
    response = HttpResponse(content_type="application/vnd.ms-excel")
    response["Content-Disposition"] = 'attachment; filename="anomaly_report.xls"'
    writer = csv.writer(response, delimiter="\t")
    writer.writerow(
        [
            "ID",
            "Type",
            "Severity",
            "Complaint Status",
            "Repair Status",
            "Repair Owner",
            "Expected Completion",
            "Road",
            "City",
            "Latitude",
            "Longitude",
            "Confidence",
            "Detected At",
        ]
    )
    for anomaly in queryset:
        writer.writerow(
            [
                anomaly.id,
                anomaly.get_anomaly_type_display(),
                anomaly.get_severity_display(),
                anomaly.get_status_display(),
                anomaly.get_repair_status_display(),
                anomaly.assigned_repair_owner,
                anomaly.expected_completion_date or "",
                anomaly.road_name,
                anomaly.city,
                anomaly.latitude,
                anomaly.longitude,
                anomaly.confidence_score,
                anomaly.detected_at.strftime("%Y-%m-%d %H:%M"),
            ]
        )
    return response


def _pdf_escape(value):
    return str(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_history_pdf(queryset):
    rows = list(queryset[:45])
    lines = ["RoadGuard Anomaly Report", "ID  Type  Severity  Complaint  Repair  Location"]
    for anomaly in rows:
        lines.append(
            f"{anomaly.id}  {anomaly.get_anomaly_type_display()}  {anomaly.get_severity_display()}  "
            f"{anomaly.get_status_display()}  {anomaly.get_repair_status_display()}  "
            f"{anomaly.road_name or anomaly.city or 'Unknown'}"
        )

    content_lines = ["BT", "/F1 14 Tf", "50 790 Td", "16 TL"]
    for line in lines:
        content_lines.append(f"({_pdf_escape(line[:95])}) Tj")
        content_lines.append("T*")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1", errors="replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    buffer = BytesIO()
    buffer.write(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(buffer.tell())
        buffer.write(f"{index} 0 obj\n".encode("ascii"))
        buffer.write(obj)
        buffer.write(b"\nendobj\n")
    xref = buffer.tell()
    buffer.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buffer.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    buffer.write(f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode("ascii"))

    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="anomaly_report.pdf"'
    return response


def seed_demo_anomalies():
    if Anomaly.objects.exists():
        update_daily_stats()
        return

    randomizer = Random(42)
    cities = [
        ("MG Road", "Bengaluru"),
        ("FC Road", "Pune"),
        ("Anna Salai", "Chennai"),
        ("Ring Road", "Hyderabad"),
        ("Civil Lines", "Delhi"),
    ]
    regions = ["Karnataka", "Maharashtra", "Tamil Nadu", "Telangana", "Delhi NCR"]
    anomaly_types = [Anomaly.POTHOLE, Anomaly.CRACK, Anomaly.HUMP]
    severities = [Anomaly.LOW, Anomaly.MEDIUM, Anomaly.HIGH]
    statuses = [Anomaly.PENDING, Anomaly.VERIFIED, Anomaly.FIXED]
    base_lat = Decimal("12.971600")
    base_lng = Decimal("77.594600")
    records = []

    for day_offset in range(8):
        for item_index in range(4):
            road_name, city = cities[(day_offset + item_index) % len(cities)]
            detected_at = timezone.now() - timedelta(days=day_offset, hours=item_index * 2)
            records.append(
                Anomaly(
                    anomaly_type=anomaly_types[(day_offset + item_index) % len(anomaly_types)],
                    latitude=base_lat + Decimal(day_offset) / Decimal("100") + Decimal(item_index) / Decimal("1000"),
                    longitude=base_lng + Decimal(item_index) / Decimal("100") + Decimal(day_offset) / Decimal("1000"),
                    confidence_score=Decimal(str(round(randomizer.uniform(0.61, 0.97), 2))),
                    severity=severities[(day_offset + item_index) % len(severities)],
                    status=statuses[(day_offset + item_index) % len(statuses)],
                    road_name=road_name,
                    city=city,
                    region=regions[(day_offset + item_index) % len(regions)],
                    vehicle_speed=Decimal(str(round(randomizer.uniform(22, 64), 2))),
                    impact_score=Decimal(str(round(randomizer.uniform(2.5, 10.8), 2))),
                    source="vehicle_mobile",
                    device_id=f"fleet-{100 + day_offset}-{item_index}",
                    sensor_event="camera_ai",
                    lane_direction="forward",
                    is_verified=(day_offset + item_index) % 2 == 0,
                    verified_at=detected_at if (day_offset + item_index) % 2 == 0 else None,
                    fixed_at=detected_at if (day_offset + item_index) % 3 == 0 else None,
                    detected_at=detected_at,
                )
            )

    Anomaly.objects.bulk_create(records)
    for offset in range(8):
        update_daily_stats(timezone.localdate() - timedelta(days=offset))
