"""
Example usage of the Road Surface Filtering Enhancement.

This file demonstrates how to use the new road filtering capabilities:
1. Process single frames with road surface validation
2. Process video files with frame-by-frame filtering
3. Extract key frames with anomalies
4. Visualize road masks and detections
5. Calculate road coverage statistics
"""

import cv2
import base64
from pathlib import Path

# Import the enhanced detection modules
from detection.ml_utils import (
    FrameProcessor,
    VideoProcessor,
    RoadSegmentationMask,
    visualize_road_mask,
    calculate_road_coverage,
    get_largest_road_region,
)


# ============================================================================
# Example 1: Process a Single Image with Road Filtering
# ============================================================================

def example_single_image_processing(image_path):
    """
    Process a single image and show results with road surface validation.
    """
    print("\n" + "="*60)
    print("Example 1: Single Image Processing with Road Filtering")
    print("="*60)
    
    # Read image
    frame = cv2.imread(image_path)
    if frame is None:
        print(f"Error: Could not read image from {image_path}")
        return
    
    # Convert to base64 for processing
    _, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    frame_b64 = "data:image/jpeg;base64," + base64.b64encode(buffer).decode("utf-8")
    
    # Process with road filtering
    processor = FrameProcessor()
    result = processor.process(frame_b64)
    
    print(f"\nImage: {image_path}")
    print(f"Anomalies detected: {result['has_anomalies']}")
    print(f"Model used: {result['model']}")
    print(f"Number of detections: {len(result['detections'])}")
    
    # Show detection details with road overlap
    if result['detections']:
        print("\nDetections (with road overlap validation):")
        for i, det in enumerate(result['detections'], 1):
            print(f"  {i}. {det['type'].upper()}")
            print(f"     - Confidence: {det['confidence']*100:.1f}%")
            print(f"     - Severity: {det['severity']}")
            print(f"     - Road overlap: {det.get('road_overlap', 'N/A')*100:.1f}%")
            print(f"     - BBox: ({det['bbox']['x1']}, {det['bbox']['y1']}) → ({det['bbox']['x2']}, {det['bbox']['y2']})")
    
    # Show road coverage stats
    road_mask = processor.road_segmentor.get_mask()
    coverage = calculate_road_coverage(road_mask)
    largest_region = get_largest_road_region(road_mask)
    
    print(f"\nRoad Surface Analysis:")
    print(f"  - Road coverage: {coverage:.1f}% of frame")
    if largest_region:
        print(f"  - Main road region: ({largest_region['x1']}, {largest_region['y1']}) → ({largest_region['x2']}, {largest_region['y2']})")
        print(f"  - Road area: {largest_region['area']} pixels")
    
    # Optionally save annotated image
    output_path = Path(image_path).stem + "_annotated.jpg"
    print(f"\nAnnotated image saved to: {output_path}")


# ============================================================================
# Example 2: Process a Video File with Road Filtering
# ============================================================================

def example_video_processing(video_path, max_frames=50):
    """
    Process a video file frame-by-frame with road filtering.
    """
    print("\n" + "="*60)
    print("Example 2: Video Processing with Road Filtering")
    print("="*60)
    
    if not Path(video_path).exists():
        print(f"Error: Video file not found at {video_path}")
        return
    
    processor = VideoProcessor(skip_frames=5)  # Process every 6th frame
    
    print(f"\nVideo: {video_path}")
    print(f"Processing (frame skip=5, max frames={max_frames})...\n")
    
    total_frames = 0
    total_detections = 0
    anomaly_frames = []
    
    for frame_data in processor.process_video(video_path, max_frames=max_frames):
        total_frames += 1
        
        # Track anomalies
        if frame_data['has_anomalies']:
            total_detections += len(frame_data['detections'])
            anomaly_frames.append(frame_data)
            
            print(f"Frame {frame_data['frame_number']} ({frame_data['timestamp_seconds']:.2f}s): "
                  f"{len(frame_data['detections'])} detections")
            
            for det in frame_data['detections']:
                print(f"  - {det['type']}: {det['confidence']*100:.0f}% "
                      f"(road overlap: {det.get('road_overlap', 1.0)*100:.0f}%)")
    
    print(f"\n{'─'*60}")
    print(f"Video Processing Summary:")
    print(f"  - Total frames processed: {total_frames}")
    print(f"  - Frames with detections: {len(anomaly_frames)}")
    print(f"  - Total detections: {total_detections}")
    
    if anomaly_frames:
        print(f"\nDetections by type:")
        type_count = {}
        for frame in anomaly_frames:
            for det in frame['detections']:
                anomaly_type = det['type']
                type_count[anomaly_type] = type_count.get(anomaly_type, 0) + 1
        
        for atype, count in sorted(type_count.items()):
            print(f"  - {atype.upper()}: {count}")


# ============================================================================
# Example 3: Extract Key Frames from Video
# ============================================================================

def example_extract_key_frames(video_path, confidence_threshold=0.70):
    """
    Extract and save key frames where anomalies are detected.
    """
    print("\n" + "="*60)
    print("Example 3: Extract Key Frames with High-Confidence Anomalies")
    print("="*60)
    
    processor = VideoProcessor(skip_frames=3)
    
    print(f"\nVideo: {video_path}")
    print(f"Extracting frames with confidence >= {confidence_threshold*100:.0f}%...\n")
    
    key_frames = processor.extract_key_frames(video_path, anomaly_threshold=confidence_threshold)
    
    print(f"Found {len(key_frames)} key frames with high-confidence anomalies:\n")
    
    for i, kf in enumerate(key_frames, 1):
        print(f"Key Frame {i}:")
        print(f"  - Video position: Frame {kf['frame_number']} ({kf['timestamp_seconds']:.2f}s)")
        print(f"  - Detection count: {len(kf['detections'])}")
        print(f"  - Model used: {kf['model']}")
        
        for det in kf['detections']:
            print(f"    • {det['type']}: {det['confidence']*100:.0f}% "
                  f"(road: {det.get('road_overlap', 1.0)*100:.0f}%)")


# ============================================================================
# Example 4: Batch Process Multiple Videos
# ============================================================================

def example_batch_processing(video_paths):
    """
    Process multiple videos and generate summary statistics.
    """
    print("\n" + "="*60)
    print("Example 4: Batch Process Multiple Videos")
    print("="*60)
    
    processor = VideoProcessor(skip_frames=5)
    
    print(f"\nProcessing {len(video_paths)} videos...\n")
    
    results = processor.batch_process_videos(video_paths)
    
    print(f"{'Video File':<40} {'Frames':<10} {'Detections':<12} {'Key Frames':<12}")
    print("─" * 75)
    
    total_all_frames = 0
    total_all_detections = 0
    total_all_key_frames = 0
    
    for video_path, stats in results.items():
        if "error" in stats:
            print(f"{Path(video_path).name:<40} {'ERROR':<10} {stats['error']:<12}")
        else:
            video_name = Path(video_path).name
            total_all_frames += stats['total_frames_processed']
            total_all_detections += stats['total_detections']
            total_all_key_frames += len(stats['anomaly_frames'])
            
            print(f"{video_name:<40} {stats['total_frames_processed']:<10} "
                  f"{stats['total_detections']:<12} {len(stats['anomaly_frames']):<12}")
    
    print("─" * 75)
    print(f"{'TOTAL':<40} {total_all_frames:<10} {total_all_detections:<12} {total_all_key_frames:<12}\n")


# ============================================================================
# Example 5: Visualization and Debugging
# ============================================================================

def example_visualization(image_path):
    """
    Demonstrate road mask visualization and debugging utilities.
    """
    print("\n" + "="*60)
    print("Example 5: Road Mask Visualization")
    print("="*60)
    
    # Read image
    frame = cv2.imread(image_path)
    if frame is None:
        print(f"Error: Could not read image from {image_path}")
        return
    
    # Generate road mask
    road_segmentor = RoadSegmentationMask()
    road_mask = road_segmentor.generate_mask(frame)
    
    print(f"\nImage: {image_path}")
    print(f"Image size: {frame.shape[1]}x{frame.shape[0]} pixels")
    
    # Calculate statistics
    coverage = calculate_road_coverage(road_mask)
    largest_region = get_largest_road_region(road_mask)
    
    print(f"\nRoad Surface Analysis:")
    print(f"  - Road coverage: {coverage:.1f}%")
    
    if largest_region:
        print(f"  - Largest road region:")
        print(f"    • Position: ({largest_region['x1']}, {largest_region['y1']}) → ({largest_region['x2']}, {largest_region['y2']})")
        print(f"    • Size: {largest_region['x2']-largest_region['x1']}x{largest_region['y2']-largest_region['y1']} pixels")
        print(f"    • Area: {largest_region['area']} pixels")
    
    # Create visualization
    visualization = visualize_road_mask(frame, road_mask, alpha=0.4)
    
    # Save visualization
    output_path = Path(image_path).stem + "_road_mask.jpg"
    cv2.imwrite(output_path, visualization)
    print(f"\nRoad mask visualization saved to: {output_path}")


# ============================================================================
# Main Entry Point
# ============================================================================

if __name__ == "__main__":
    print("\n" + "="*60)
    print("Road Surface Filtering Examples")
    print("="*60)
    
    # Example with a sample image (uncomment and adjust path)
    # example_single_image_processing("path/to/sample_image.jpg")
    
    # Example with a sample video (uncomment and adjust path)
    # example_video_processing("path/to/sample_video.mp4", max_frames=100)
    
    # Extract key frames from video
    # example_extract_key_frames("path/to/sample_video.mp4", confidence_threshold=0.70)
    
    # Batch process multiple videos
    # example_batch_processing([
    #     "path/to/video1.mp4",
    #     "path/to/video2.mp4",
    #     "path/to/video3.mp4",
    # ])
    
    # Visualization and debugging
    # example_visualization("path/to/sample_image.jpg")
    
    print("\n" + "="*60)
    print("Note: Uncomment the examples above and provide real file paths")
    print("to run the demonstrations.")
    print("="*60 + "\n")
