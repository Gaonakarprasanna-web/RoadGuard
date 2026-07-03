import base64
from decimal import Decimal
from pathlib import Path

import cv2
import numpy as np


MODEL_DIR = Path(__file__).resolve().parent / "models"
NO_ROAD_MESSAGE = "No road detected"
MIN_CONFIDENCE_BY_TYPE = {
    "pothole": 0.76,
    "crack": 0.70,
    "hump": 0.70,
}
MIN_ROAD_OVERLAP_BY_TYPE = {
    "pothole": 0.78,
    "crack": 0.62,
    "hump": 0.66,
}


class RoadSegmentationMask:
    """
    Detects the road surface area to filter out detections on non-road objects.
    Uses color-based segmentation and morphological operations.
    """

    def __init__(self):
        self.road_mask = None
        self.last_frame_shape = None
        self.last_road_info = {
            "road_detected": False,
            "road_coverage": 0.0,
            "bottom_coverage": 0.0,
            "message": NO_ROAD_MESSAGE,
        }

    def generate_mask(self, frame):
        """
        Generate a binary mask of the road surface.
        Road surfaces are typically dark gray asphalt in the lower/middle portion of the frame.
        
        Args:
            frame: Input image (BGR format)
            
        Returns:
            Binary mask where road pixels are white (255)
        """
        h, w = frame.shape[:2]

        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # Candidate asphalt/concrete pixels: low to moderate saturation, not sky-bright,
        # not green vegetation, and not the highly saturated colors common on vehicles/clothes.
        low_saturation = cv2.inRange(hsv[:, :, 1], 0, 82)
        reasonable_value = cv2.inRange(hsv[:, :, 2], 28, 210)
        green_vegetation = cv2.inRange(hsv, np.array([35, 45, 35]), np.array([95, 255, 255]))
        sky_blue = cv2.inRange(hsv, np.array([85, 20, 110]), np.array([130, 180, 255]))
        skin_wood = cv2.inRange(hsv, np.array([0, 35, 45]), np.array([28, 180, 245]))
        road_mask = cv2.bitwise_and(low_saturation, reasonable_value)
        road_mask = cv2.bitwise_and(road_mask, cv2.bitwise_not(green_vegetation))
        road_mask = cv2.bitwise_and(road_mask, cv2.bitwise_not(sky_blue))
        road_mask = cv2.bitwise_and(road_mask, cv2.bitwise_not(skin_wood))

        # Use edges/texture to keep flat walls and sky from becoming road candidates.
        texture = cv2.Laplacian(gray, cv2.CV_64F)
        texture = cv2.convertScaleAbs(texture)
        _, texture_mask = cv2.threshold(texture, 7, 255, cv2.THRESH_BINARY)
        texture_mask = cv2.dilate(texture_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)), iterations=1)
        road_mask = cv2.bitwise_and(road_mask, texture_mask)

        # Perspective ROI: most road pixels in dashcam/mobile frames sit in this trapezoid.
        roi = np.zeros((h, w), dtype=np.uint8)
        polygon = np.array([[
            (int(w * 0.06), h - 1),
            (int(w * 0.94), h - 1),
            (int(w * 0.72), int(h * 0.36)),
            (int(w * 0.28), int(h * 0.36)),
        ]], dtype=np.int32)
        cv2.fillPoly(roi, polygon, 255)
        road_mask = cv2.bitwise_and(road_mask, roi)

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
        road_mask = cv2.morphologyEx(road_mask, cv2.MORPH_CLOSE, kernel, iterations=3)
        road_mask = cv2.morphologyEx(road_mask, cv2.MORPH_OPEN, kernel, iterations=1)

        # Keep only road-like connected regions that touch the lower image area.
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(road_mask, connectivity=8)
        cleaned = np.zeros_like(road_mask)
        min_area = max(1800, int(h * w * 0.045))
        for label in range(1, num_labels):
            x, y, comp_w, comp_h, area = stats[label]
            touches_bottom = y + comp_h >= int(h * 0.86)
            reaches_lower_center = labels[min(h - 1, int(h * 0.88)), int(w * 0.5)] == label
            tall_enough = comp_h >= int(h * 0.24)
            broad_enough = comp_w >= int(w * 0.22)
            if area >= min_area and tall_enough and broad_enough and touches_bottom and reaches_lower_center:
                cleaned[labels == label] = 255

        road_mask = cleaned

        self.road_mask = road_mask
        self.last_frame_shape = frame.shape[:2]
        self.last_road_info = road_presence_info(road_mask, frame)
        return road_mask

    def get_mask(self):
        """Return the last generated road mask."""
        return self.road_mask if self.road_mask is not None else None

    def road_info(self):
        """Return metadata about whether a real road surface was found."""
        return dict(self.last_road_info)

    def has_road_surface(self):
        return bool(self.last_road_info.get("road_detected"))


def road_presence_info(road_mask, frame=None):
    if road_mask is None:
        return {
            "road_detected": False,
            "road_coverage": 0.0,
            "bottom_coverage": 0.0,
            "message": NO_ROAD_MESSAGE,
        }

    h, w = road_mask.shape[:2]
    road_pixels = road_mask >= 128
    coverage = float(np.count_nonzero(road_pixels) / max(road_mask.size, 1))
    lower_half = road_pixels[int(h * 0.50):, :]
    bottom_band = road_pixels[int(h * 0.78):, :]
    center_band = road_pixels[int(h * 0.60):, int(w * 0.35):int(w * 0.65)]
    lower_coverage = float(np.count_nonzero(lower_half) / max(lower_half.size, 1))
    bottom_coverage = float(np.count_nonzero(bottom_band) / max(bottom_band.size, 1))
    center_coverage = float(np.count_nonzero(center_band) / max(center_band.size, 1))
    bottom_center = road_pixels[int(h * 0.82):, int(w * 0.42):int(w * 0.58)]
    bottom_center_coverage = float(np.count_nonzero(bottom_center) / max(bottom_center.size, 1))

    row_60 = road_pixels[int(h * 0.60), :]
    row_82 = road_pixels[int(h * 0.82), :]
    mid_width = float(np.count_nonzero(row_60)) / max(w, 1)
    bottom_width = float(np.count_nonzero(row_82)) / max(w, 1)
    perspective_ok = bottom_width >= 0.28 and mid_width >= 0.08 and bottom_width >= mid_width * 1.15

    texture_ok = True
    if frame is not None:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        road_gray = gray[road_pixels]
        texture_ok = bool(road_gray.size and np.std(road_gray) >= 11.0)

    road_detected = (
        coverage >= 0.075
        and lower_coverage >= 0.15
        and bottom_coverage >= 0.26
        and center_coverage >= 0.13
        and bottom_center_coverage >= 0.22
        and perspective_ok
        and texture_ok
    )
    return {
        "road_detected": bool(road_detected),
        "road_coverage": round(coverage, 3),
        "bottom_coverage": round(bottom_coverage, 3),
        "message": "Road detected" if road_detected else NO_ROAD_MESSAGE,
    }


def calculate_bbox_road_overlap(bbox, road_mask):
    """
    Calculate the overlap between a bounding box and the road mask.
    
    Args:
        bbox: Dictionary with keys 'x1', 'y1', 'x2', 'y2'
        road_mask: Binary mask where road pixels are white (255)
        
    Returns:
        Tuple of (overlap_ratio, is_on_road) where:
        - overlap_ratio: Float 0-1, proportion of bbox that overlaps with road
        - is_on_road: Boolean, True if at least 50% of bbox is on road
    """
    if road_mask is None:
        return 0.0, False
    
    x1, y1, x2, y2 = bbox["x1"], bbox["y1"], bbox["x2"], bbox["y2"]
    h, w = road_mask.shape[:2]
    
    # Clip to frame bounds
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(w - 1, x2)
    y2 = min(h - 1, y2)
    
    # If bbox is outside frame, reject it
    if x1 >= x2 or y1 >= y2:
        return 0.0, False
    
    # Extract road mask region for this bbox
    bbox_region = road_mask[y1:y2, x1:x2]

    bbox_area = bbox_region.size
    road_area = np.count_nonzero(bbox_region >= 128)

    if bbox_area == 0:
        return 0.0, False

    overlap_ratio = road_area / bbox_area
    center_x = min(max((x1 + x2) // 2, 0), w - 1)
    center_y = min(max((y1 + y2) // 2, 0), h - 1)
    bottom_y = min(max(y2 - 1, 0), h - 1)
    center_on_road = road_mask[center_y, center_x] >= 128
    bottom_on_road = road_mask[bottom_y, center_x] >= 128
    is_on_road = bool(overlap_ratio >= 0.68 and center_on_road and bottom_on_road)

    return float(overlap_ratio), is_on_road


def mask_frame_to_road(frame, road_mask):
    """Hide non-road pixels before classical CV detectors run."""
    if road_mask is None:
        return frame
    masked = frame.copy()
    road_pixels = frame[road_mask >= 128]
    fill = np.median(road_pixels, axis=0).astype(np.uint8) if road_pixels.size else np.array([120, 120, 120], dtype=np.uint8)
    masked[road_mask < 128] = fill
    return masked


def filter_detections_by_road(detections, road_mask):
    """
    Filter detections to keep only those on the road surface.
    
    Args:
        detections: List of detection dictionaries with 'bbox' and 'confidence'
        road_mask: Binary mask where road pixels are white (255)
        
    Returns:
        Filtered list of detections that are on the road
    """
    if road_mask is None:
        return detections
    
    filtered = []
    for detection in detections:
        anomaly_type = detection.get("type", "")
        min_confidence = MIN_CONFIDENCE_BY_TYPE.get(anomaly_type, 0.70)
        if float(detection.get("confidence", 0)) < min_confidence:
            continue
        overlap_ratio, is_on_road = calculate_bbox_road_overlap(detection["bbox"], road_mask)
        min_overlap = MIN_ROAD_OVERLAP_BY_TYPE.get(anomaly_type, 0.60)
        
        if is_on_road and overlap_ratio >= min_overlap:
            detection["road_overlap"] = round(float(overlap_ratio), 2)
            filtered.append(detection)
    
    return filtered


class BaseDetector:
    anomaly_type = ""
    color = (0, 0, 255)

    def detect(self, frame):
        raise NotImplementedError

    def _result(self, bbox, confidence, detail):
        return {
            "type": self.anomaly_type,
            "bbox": {
                "x1": int(bbox[0]),
                "y1": int(bbox[1]),
                "x2": int(bbox[2]),
                "y2": int(bbox[3]),
            },
            "confidence": round(float(confidence), 2),
            "severity": self._severity(confidence),
            "detail": detail,
        }

    def _severity(self, confidence):
        value = Decimal(str(confidence))
        if value >= Decimal("0.88"):
            return "high"
        if value >= Decimal("0.73"):
            return "medium"
        return "low"


class OpenCVRoadDetector:
    classes = ["pothole", "crack", "speed_bump"]

    def __init__(self):
        self.net = None
        self.output_layers = None
        weights = MODEL_DIR / "road_anomaly.weights"
        config = MODEL_DIR / "road_anomaly.cfg"
        if weights.exists() and config.exists():
            self.net = cv2.dnn.readNet(str(weights), str(config))
            layer_names = self.net.getLayerNames()
            self.output_layers = [layer_names[i - 1] for i in self.net.getUnconnectedOutLayers().flatten()]

    @property
    def is_ready(self):
        return self.net is not None

    def infer(self, frame):
        if not self.is_ready:
            return []

        height, width = frame.shape[:2]
        blob = cv2.dnn.blobFromImage(frame, scalefactor=1 / 255.0, size=(416, 416), swapRB=True, crop=False)
        self.net.setInput(blob)
        outputs = self.net.forward(self.output_layers)
        detections = []

        for output in outputs:
            for prediction in output:
                scores = prediction[5:]
                class_id = int(np.argmax(scores))
                anomaly_type = self.classes[class_id].replace("speed_bump", "hump") if class_id < len(self.classes) else ""
                confidence = float(scores[class_id]) if class_id < len(self.classes) else 0.0
                if confidence < MIN_CONFIDENCE_BY_TYPE.get(anomaly_type, 0.70) or class_id >= len(self.classes):
                    continue

                center_x = int(prediction[0] * width)
                center_y = int(prediction[1] * height)
                box_width = int(prediction[2] * width)
                box_height = int(prediction[3] * height)
                x1 = max(center_x - box_width // 2, 0)
                y1 = max(center_y - box_height // 2, 0)
                x2 = min(x1 + box_width, width - 1)
                y2 = min(y1 + box_height, height - 1)
                detections.append(
                    {
                        "type": anomaly_type,
                        "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                        "confidence": round(confidence, 2),
                        "severity": "high" if confidence >= 0.82 else "medium",
                        "detail": "YOLO detection",
                    }
                )

        return detections


class PotholeDetector(BaseDetector):
    anomaly_type = "pothole"
    color = (36, 36, 255)

    def detect(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (7, 7), 0)
        _, dark_regions = cv2.threshold(blur, 75, 255, cv2.THRESH_BINARY_INV)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        dark_regions = cv2.morphologyEx(dark_regions, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(dark_regions, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_height, frame_width = gray.shape[:2]
        min_area = max(900, int(frame_width * frame_height * 0.002))
        results = []

        for contour in contours:
            area = cv2.contourArea(contour)
            if area < min_area:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if y < int(frame_height * 0.18):
                continue
            aspect_ratio = w / max(h, 1)
            if not 0.6 <= aspect_ratio <= 3.5:
                continue
            hull = cv2.convexHull(contour)
            hull_area = max(cv2.contourArea(hull), 1.0)
            solidity = area / hull_area
            perimeter = max(cv2.arcLength(contour, True), 1.0)
            irregularity = min((perimeter * perimeter) / (4 * np.pi * area), 5.0)
            darkness = float(np.mean(blur[y : y + h, x : x + w]))
            confidence = min(
                0.95,
                0.52
                + max(0.0, 1.0 - min(darkness / 120.0, 1.0)) * 0.18
                + min(area / (frame_width * frame_height * 0.05), 1.0) * 0.12
                + min(max(irregularity - 1.0, 0.0) / 2.5, 1.0) * 0.1
                + min(max(1.0 - solidity, 0.0) / 0.5, 1.0) * 0.08
            )
            if confidence < MIN_CONFIDENCE_BY_TYPE["pothole"]:
                continue
            results.append(self._result((x, y, x + w, y + h), confidence, "Depressed dark road surface"))

        return results[:3]


class CrackDetector(BaseDetector):
    anomaly_type = "crack"
    color = (255, 140, 0)

    def detect(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blur, 60, 160)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        edges = cv2.dilate(edges, kernel, iterations=1)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        frame_height, frame_width = gray.shape[:2]
        results = []

        for contour in contours:
            area = cv2.contourArea(contour)
            if area < 120:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if y < int(frame_height * 0.12):
                continue
            aspect_ratio = max(w, h) / max(min(w, h), 1)
            if aspect_ratio < 3.2:
                continue
            roi = edges[y : y + h, x : x + w]
            edge_density = float(np.count_nonzero(roi)) / max(roi.size, 1)
            confidence = min(
                0.91,
                0.56 + min(edge_density / 0.26, 1.0) * 0.2 + min(aspect_ratio / 12.0, 1.0) * 0.18
            )
            if confidence < MIN_CONFIDENCE_BY_TYPE["crack"]:
                continue
            results.append(self._result((x, y, x + w, y + h), confidence, "Linear fracture pattern"))

        results.sort(key=lambda item: item["confidence"], reverse=True)
        return results[:4]


class SpeedBreakerDetector(BaseDetector):
    anomaly_type = "hump"
    color = (60, 220, 220)

    def detect(self, frame):
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        yellow_mask = cv2.inRange(hsv, (12, 40, 120), (40, 255, 255))
        white_mask = cv2.inRange(hsv, (0, 0, 180), (180, 80, 255))
        stripes = cv2.bitwise_or(yellow_mask, white_mask)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 5))
        stripes = cv2.morphologyEx(stripes, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(stripes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_height, frame_width = frame.shape[:2]
        min_area = max(700, int(frame_width * frame_height * 0.0015))
        results = []

        for contour in contours:
            area = cv2.contourArea(contour)
            if area < min_area:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if y < int(frame_height * 0.2):
                continue
            aspect_ratio = w / max(h, 1)
            if aspect_ratio < 2.4 or h > int(frame_height * 0.25):
                continue
            fill_ratio = area / max(w * h, 1)
            confidence = min(0.93, 0.55 + min(aspect_ratio / 8.0, 1.0) * 0.18 + min(fill_ratio, 1.0) * 0.18)
            if confidence < MIN_CONFIDENCE_BY_TYPE["hump"]:
                continue
            results.append(self._result((x, y, x + w, y + h), confidence, "Raised stripe pattern"))

        return results[:3]


def decode_image(image_b64):
    payload = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    image_bytes = base64.b64decode(payload)
    image_array = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode image.")
    return image


def encode_image(frame):
    ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    if not ok:
        raise ValueError("Unable to encode image.")
    return "data:image/jpeg;base64," + base64.b64encode(buffer).decode("utf-8")
