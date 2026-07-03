"""
Video processing module for road anomaly detection with road surface filtering.
Processes video files frame-by-frame, detecting anomalies only on road surfaces.
"""

import cv2
from pathlib import Path

from .frame_processor import FrameProcessor
from .detectors import encode_image


class VideoProcessor:
    """
    Process video files for road anomalies with road surface filtering.
    Extracts frames at configurable intervals and applies detection.
    """

    def __init__(self, skip_frames=5):
        """
        Initialize the video processor.
        
        Args:
            skip_frames: Number of frames to skip between detections (default: 5)
                        This reduces processing time while maintaining detection coverage.
        """
        self.frame_processor = FrameProcessor()
        self.skip_frames = skip_frames

    def process_video(self, video_path, max_frames=None):
        """
        Process a video file for road anomalies.
        
        Args:
            video_path: Path to the video file
            max_frames: Maximum number of frames to process (None = all frames)
            
        Yields:
            Dictionary containing:
            - frame_number: Index of the frame
            - timestamp_seconds: Video timestamp in seconds
            - annotated_image: Base64-encoded annotated frame
            - detections: List of detected anomalies
            - has_anomalies: Boolean indicating if anomalies were found
            - model: Detection model used
            - road_overlay: Base64-encoded road mask overlay (optional)
        """
        if not Path(video_path).exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Cannot open video file: {video_path}")

        frame_count = 0
        processed_count = 0

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # Skip frames based on configuration
                if frame_count % (self.skip_frames + 1) != 0:
                    frame_count += 1
                    continue

                # Get video metadata
                fps = cap.get(cv2.CAP_PROP_FPS) or 30
                timestamp_seconds = frame_count / fps

                # Convert frame to base64 for processing
                success, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                if not success:
                    frame_count += 1
                    continue

                import base64
                frame_b64 = "data:image/jpeg;base64," + base64.b64encode(buffer).decode("utf-8")

                # Process frame with road filtering
                result = self.frame_processor.process(frame_b64)

                # Add metadata
                result["frame_number"] = frame_count
                result["timestamp_seconds"] = round(timestamp_seconds, 2)

                # Add road mask visualization if anomalies detected
                if result["has_anomalies"]:
                    road_mask = self.frame_processor.road_segmentor.get_mask()
                    if road_mask is not None:
                        # Create a colored visualization of the road mask
                        road_viz = cv2.cvtColor(road_mask, cv2.COLOR_GRAY2BGR)
                        # Apply a heatmap color (blue for road)
                        road_viz[road_mask > 0] = [255, 100, 0]  # Cyan for road areas
                        _, viz_buffer = cv2.imencode(".jpg", road_viz, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                        result["road_overlay"] = "data:image/jpeg;base64," + base64.b64encode(viz_buffer).decode("utf-8")

                yield result
                processed_count += 1

                frame_count += 1

                # Check max frames limit
                if max_frames and processed_count >= max_frames:
                    break

        finally:
            cap.release()

    def extract_key_frames(self, video_path, anomaly_threshold=0.5):
        """
        Extract key frames from video where anomalies are detected.
        
        Args:
            video_path: Path to the video file
            anomaly_threshold: Confidence threshold for anomaly detection (0-1)
            
        Returns:
            List of dictionaries with frame info and detections
        """
        key_frames = []

        for frame_data in self.process_video(video_path):
            if frame_data["has_anomalies"]:
                # Filter detections by confidence threshold
                high_confidence = [
                    d for d in frame_data["detections"]
                    if d["confidence"] >= anomaly_threshold
                ]

                if high_confidence:
                    key_frames.append({
                        "frame_number": frame_data["frame_number"],
                        "timestamp_seconds": frame_data["timestamp_seconds"],
                        "detections": high_confidence,
                        "annotated_image": frame_data["annotated_image"],
                        "model": frame_data["model"],
                        "road_overlay": frame_data.get("road_overlay"),
                    })

        return key_frames

    def batch_process_videos(self, video_paths, callback=None):
        """
        Process multiple video files.
        
        Args:
            video_paths: List of video file paths
            callback: Optional callback function(video_path, frame_data) for each frame
            
        Returns:
            Dictionary with results for each video
        """
        results = {}

        for video_path in video_paths:
            results[video_path] = {
                "total_frames_processed": 0,
                "total_detections": 0,
                "anomaly_frames": [],
            }

            try:
                for frame_data in self.process_video(video_path):
                    results[video_path]["total_frames_processed"] += 1

                    if frame_data["has_anomalies"]:
                        results[video_path]["total_detections"] += len(frame_data["detections"])
                        results[video_path]["anomaly_frames"].append({
                            "frame_number": frame_data["frame_number"],
                            "timestamp_seconds": frame_data["timestamp_seconds"],
                            "detections": frame_data["detections"],
                        })

                    if callback:
                        callback(video_path, frame_data)

            except Exception as e:
                results[video_path]["error"] = str(e)

        return results
