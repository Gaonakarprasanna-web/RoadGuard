import cv2

from .detectors import (
    CrackDetector,
    OpenCVRoadDetector,
    PotholeDetector,
    RoadSegmentationMask,
    SpeedBreakerDetector,
    decode_image,
    encode_image,
    filter_detections_by_road,
    mask_frame_to_road,
    NO_ROAD_MESSAGE,
)


class FrameProcessor:
    def __init__(self):
        self.yolo_detector = OpenCVRoadDetector()
        self.cv_detectors = [PotholeDetector(), CrackDetector(), SpeedBreakerDetector()]
        self.road_segmentor = RoadSegmentationMask()

    def process(self, image_b64):
        frame = decode_image(image_b64)
        
        # Generate road surface mask for this frame
        road_mask = self.road_segmentor.generate_mask(frame)
        road_info = self.road_segmentor.road_info()
        if not road_info["road_detected"]:
            return {
                "annotated_image": encode_image(frame),
                "detections": [],
                "has_anomalies": False,
                "model": "road-surface-validator",
                "road_detected": False,
                "detection_skipped": True,
                "message": NO_ROAD_MESSAGE,
                "road_coverage": road_info["road_coverage"],
                "bottom_coverage": road_info["bottom_coverage"],
            }

        road_only_frame = mask_frame_to_road(frame, road_mask)
        
        # Get detections from YOLO or fallback to CV detectors
        detections = self.yolo_detector.infer(road_only_frame) if self.yolo_detector.is_ready else []
        model_name = "yolo" if detections else "opencv-road-ai"

        if not detections:
            for detector in self.cv_detectors:
                detections.extend(detector.detect(road_only_frame))
        
        # Filter detections to keep only those on the road surface
        detections = filter_detections_by_road(detections, road_mask)

        annotated = frame.copy()
        for detection in detections:
            bbox = detection["bbox"]
            color = self._box_color(detection["type"])
            label = f"{detection['type'].replace('_', ' ')} {int(detection['confidence'] * 100)}%"
            self._draw_box(annotated, bbox, label, color)

        return {
            "annotated_image": encode_image(annotated),
            "detections": detections,
            "has_anomalies": bool(detections),
            "model": model_name,
            "road_detected": True,
            "detection_skipped": False,
            "message": "Road detected. Anomaly detection completed.",
            "road_coverage": road_info["road_coverage"],
            "bottom_coverage": road_info["bottom_coverage"],
        }

    def _draw_box(self, frame, bbox, label, color):
        x1, y1, x2, y2 = bbox["x1"], bbox["y1"], bbox["x2"], bbox["y2"]
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        (text_width, text_height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        label_top = max(y1 - text_height - 12, 0)
        cv2.rectangle(frame, (x1, label_top), (x1 + text_width + 14, y1), color, -1)
        cv2.putText(
            frame,
            label,
            (x1 + 7, y1 - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    def _box_color(self, anomaly_type):
        palette = {
            "pothole": (30, 30, 230),
            "crack": (255, 140, 0),
            "hump": (0, 200, 255),
        }
        return palette.get(anomaly_type, (87, 185, 255))
