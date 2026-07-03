"""
Road surface segmentation utilities for anomaly detection.
Provides road mask generation, visualization, and validation helpers.
"""

import base64
import cv2
import numpy as np


def visualize_road_mask(frame, road_mask, alpha=0.3):
    """
    Overlay road mask on the original frame for visualization.
    
    Args:
        frame: Original frame (BGR)
        road_mask: Binary road mask (0-255)
        alpha: Transparency of the overlay (0-1)
        
    Returns:
        Frame with road mask overlay
    """
    if road_mask is None:
        return frame
    
    # Create colored overlay
    overlay = frame.copy()
    overlay[road_mask > 0] = (0, 255, 0)  # Green for road areas
    
    # Blend the overlay with the original
    result = cv2.addWeighted(frame, 1 - alpha, overlay, alpha, 0)
    return result


def encode_road_mask(road_mask):
    """
    Encode road mask as base64 JPEG image.
    
    Args:
        road_mask: Binary road mask (0-255)
        
    Returns:
        Base64-encoded JPEG string
    """
    if road_mask is None:
        return None
    
    # Convert grayscale to BGR for encoding
    colored_mask = cv2.cvtColor(road_mask, cv2.COLOR_GRAY2BGR)
    
    success, buffer = cv2.imencode(".jpg", colored_mask, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not success:
        return None
    
    return "data:image/jpeg;base64," + base64.b64encode(buffer).decode("utf-8")


def validate_detection_on_road(bbox, road_mask, min_overlap=0.60):
    """
    Validate if a detection bounding box is on the road surface.
    
    Args:
        bbox: Dictionary with 'x1', 'y1', 'x2', 'y2' keys
        road_mask: Binary road mask
        min_overlap: Minimum overlap ratio required (0-1)
        
    Returns:
        Tuple of (is_valid, overlap_ratio, road_pixels)
    """
    if road_mask is None:
        return True, 1.0, 0
    
    x1, y1, x2, y2 = bbox["x1"], bbox["y1"], bbox["x2"], bbox["y2"]
    h, w = road_mask.shape[:2]
    
    # Clip to frame bounds
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(w - 1, x2)
    y2 = min(h - 1, y2)
    
    if x1 >= x2 or y1 >= y2:
        return False, 0.0, 0
    
    # Extract region and calculate overlap
    bbox_region = road_mask[y1:y2, x1:x2]
    bbox_area = bbox_region.size
    road_pixels = np.count_nonzero(bbox_region >= 128)
    
    if bbox_area == 0:
        return False, 0.0, 0
    
    overlap_ratio = road_pixels / bbox_area
    center_x = min(max((x1 + x2) // 2, 0), w - 1)
    center_y = min(max((y1 + y2) // 2, 0), h - 1)
    bottom_y = min(max(y2 - 1, 0), h - 1)
    center_on_road = road_mask[center_y, center_x] >= 128
    bottom_on_road = road_mask[bottom_y, center_x] >= 128
    is_valid = bool(overlap_ratio >= min_overlap and (center_on_road or bottom_on_road))
    
    return is_valid, float(overlap_ratio), int(road_pixels)


def refine_road_mask(road_mask, iterations=3):
    """
    Refine a road mask using morphological operations.
    
    Args:
        road_mask: Binary road mask
        iterations: Number of erosion/dilation iterations
        
    Returns:
        Refined road mask
    """
    if road_mask is None:
        return None
    
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    
    # Apply morphological opening to remove noise
    refined = cv2.morphologyEx(road_mask, cv2.MORPH_OPEN, kernel, iterations=iterations)
    
    # Apply closing to fill small holes
    refined = cv2.morphologyEx(refined, cv2.MORPH_CLOSE, kernel, iterations=iterations)
    
    return refined


def extract_road_regions(road_mask):
    """
    Extract connected road regions from the road mask.
    
    Args:
        road_mask: Binary road mask
        
    Returns:
        List of contours representing road regions
    """
    if road_mask is None:
        return []
    
    contours, _ = cv2.findContours(road_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return contours


def get_largest_road_region(road_mask):
    """
    Get the bounding box of the largest road region.
    
    Args:
        road_mask: Binary road mask
        
    Returns:
        Dictionary with 'x1', 'y1', 'x2', 'y2' keys or None if no regions found
    """
    contours = extract_road_regions(road_mask)
    
    if not contours:
        return None
    
    # Find the largest contour
    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)
    
    return {
        "x1": x,
        "y1": y,
        "x2": x + w,
        "y2": y + h,
        "area": w * h,
    }


def calculate_road_coverage(road_mask):
    """
    Calculate the percentage of frame covered by road.
    
    Args:
        road_mask: Binary road mask
        
    Returns:
        Float percentage (0-100)
    """
    if road_mask is None:
        return 0.0
    
    total_pixels = road_mask.size
    road_pixels = np.count_nonzero(road_mask)
    
    return (road_pixels / total_pixels) * 100 if total_pixels > 0 else 0.0
