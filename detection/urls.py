from django.urls import path

from .views import (
    detection_page,
    process_frame_api,
    start_detection_api,
    stop_detection_api,
    tracking_events_api,
    tracking_snapshot_api,
    update_location_api,
)

urlpatterns = [
    path("detect/", detection_page, name="detect"),
    path("api/detection/start/", start_detection_api, name="api-detection-start"),
    path("api/detection/stop/", stop_detection_api, name="api-detection-stop"),
    path("api/detection/location/", update_location_api, name="api-detection-location"),
    path("api/detection/tracking/", tracking_snapshot_api, name="api-detection-tracking"),
    path("api/detection/tracking/events/", tracking_events_api, name="api-detection-tracking-events"),
    path("api/detection/process-frame/", process_frame_api, name="api-process-frame"),
]
