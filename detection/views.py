import json
import math
import time
from datetime import datetime, timezone as datetime_timezone

from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .ml_utils import FrameProcessor
from .models import DetectionSession, VehicleTrackPoint

frame_processor = FrameProcessor()


def resolve_recorded_at(value):
    if value in (None, ""):
        return timezone.now()
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 9999999999 else value
        return datetime.fromtimestamp(seconds, tz=datetime_timezone.utc)
    parsed = parse_datetime(str(value))
    if not parsed:
        return timezone.now()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, datetime_timezone.utc)
    return parsed


def haversine_distance_km(first_point, second_point):
    lat1 = math.radians(float(first_point.latitude))
    lon1 = math.radians(float(first_point.longitude))
    lat2 = math.radians(float(second_point.latitude))
    lon2 = math.radians(float(second_point.longitude))
    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1
    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    return 6371 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def speed_alert_level(speed_kmh):
    if speed_kmh is None:
        return "normal"
    if speed_kmh > 80:
        return "red"
    if speed_kmh > 60:
        return "orange"
    return "normal"


def calculate_speed_kmh(point, previous_point=None):
    if not point:
        return None
    if previous_point is None:
        previous_point = (
            VehicleTrackPoint.objects.filter(
                session_id=point.session_id,
                recorded_at__lt=point.recorded_at,
            )
            .order_by("-recorded_at", "-id")
            .first()
        )
    if not previous_point:
        return None

    seconds = (point.recorded_at - previous_point.recorded_at).total_seconds()
    if seconds <= 0:
        return None
    return round((haversine_distance_km(previous_point, point) / seconds) * 3600, 1)


def serialize_track_point(point, previous_point=None):
    speed_kmh = calculate_speed_kmh(point, previous_point)
    return {
        "id": point.id,
        "session_id": point.session_id,
        "latitude": float(point.latitude),
        "longitude": float(point.longitude),
        "recorded_at": point.recorded_at.strftime("%Y-%m-%d %H:%M:%S"),
        "speed_kmh": speed_kmh,
        "speed_alert": speed_alert_level(speed_kmh),
    }


def resolve_session(session_id=None):
    if session_id:
        return DetectionSession.objects.filter(pk=session_id).first()
    return DetectionSession.objects.filter(status=DetectionSession.ACTIVE).order_by("-started_at").first()


def parse_coordinate(value, minimum, maximum):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if minimum <= parsed <= maximum:
        return parsed
    return None


@require_GET
def detection_page(request):
    return render(request, "detection/live_detection.html")


@csrf_exempt
@require_POST
def start_detection_api(request):
    try:
        body = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    latitude = parse_coordinate(body.get("latitude"), -90, 90)
    longitude = parse_coordinate(body.get("longitude"), -180, 180)
    session = DetectionSession.objects.create(start_latitude=latitude, start_longitude=longitude)
    if latitude is not None and longitude is not None:
        VehicleTrackPoint.objects.create(
            session=session,
            latitude=latitude,
            longitude=longitude,
            recorded_at=resolve_recorded_at(body.get("timestamp") or body.get("recorded_at")),
        )
    return JsonResponse({"ok": True, "session_id": session.id})


@csrf_exempt
@require_POST
def stop_detection_api(request):
    try:
        body = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    session_id = body.get("session_id")
    if not session_id:
        return JsonResponse({"ok": False, "error": "session_id is required."}, status=400)

    try:
        session = DetectionSession.objects.get(pk=session_id)
    except DetectionSession.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Session not found."}, status=404)

    latitude = parse_coordinate(body.get("latitude"), -90, 90)
    longitude = parse_coordinate(body.get("longitude"), -180, 180)
    session.end_latitude = latitude
    session.end_longitude = longitude
    session.ended_at = timezone.now()
    session.status = DetectionSession.STOPPED
    session.save(update_fields=["end_latitude", "end_longitude", "ended_at", "status"])
    if latitude not in (None, "") and longitude not in (None, ""):
        VehicleTrackPoint.objects.create(
            session=session,
            latitude=latitude,
            longitude=longitude,
            recorded_at=resolve_recorded_at(body.get("timestamp") or body.get("recorded_at")),
        )
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def update_location_api(request):
    try:
        body = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    session_id = body.get("session_id")
    latitude = parse_coordinate(body.get("latitude"), -90, 90)
    longitude = parse_coordinate(body.get("longitude"), -180, 180)
    if not session_id:
        return JsonResponse({"ok": False, "error": "session_id is required."}, status=400)
    if latitude is None or longitude is None:
        return JsonResponse({"ok": False, "error": "valid latitude and longitude are required."}, status=400)

    session = resolve_session(session_id)
    if not session:
        return JsonResponse({"ok": False, "error": "Session not found."}, status=404)

    point = VehicleTrackPoint.objects.create(
        session=session,
        latitude=latitude,
        longitude=longitude,
        recorded_at=resolve_recorded_at(body.get("timestamp") or body.get("recorded_at")),
    )
    return JsonResponse({"ok": True, "track_point": serialize_track_point(point)})


@require_GET
def tracking_snapshot_api(request):
    session = resolve_session(request.GET.get("session_id"))
    if not session:
        return JsonResponse({"ok": True, "active_session": None, "current_position": None, "path": []})

    points = list(session.track_points.order_by("-recorded_at")[:200])
    points.reverse()
    current_point = points[-1] if points else None
    serialized_path = [
        serialize_track_point(point, points[index - 1] if index else None)
        for index, point in enumerate(points)
    ]
    return JsonResponse(
        {
            "ok": True,
            "active_session": {
                "id": session.id,
                "status": session.status,
                "started_at": session.started_at.strftime("%Y-%m-%d %H:%M:%S"),
            },
            "current_position": serialized_path[-1] if current_point and serialized_path else None,
            "path": serialized_path,
        }
    )


@require_GET
def tracking_events_api(request):
    def event_stream():
        last_seen_id = 0
        try:
            last_seen_id = int(request.GET.get("last_id", "0"))
        except (TypeError, ValueError):
            last_seen_id = 0

        while True:
            points = list(
                VehicleTrackPoint.objects.select_related("session")
                .filter(id__gt=last_seen_id, session__status=DetectionSession.ACTIVE)
                .order_by("id")[:25]
            )
            if points:
                for point in points:
                    last_seen_id = point.id
                    yield f"id: {point.id}\n"
                    yield "event: track\n"
                    yield f"data: {json.dumps(serialize_track_point(point))}\n\n"
            else:
                yield "event: heartbeat\n"
                yield "data: keepalive\n\n"
            time.sleep(3)

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


@csrf_exempt
@require_POST
def process_frame_api(request):
    try:
        body = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    image_b64 = body.get("frame")
    if not image_b64:
        return JsonResponse({"ok": False, "error": "Frame is required."}, status=400)

    try:
        result = frame_processor.process(image_b64)
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, **result})
