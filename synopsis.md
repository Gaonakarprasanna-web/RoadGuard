# AI-Based Road Anomaly Detection System — Django Web Application Blueprint

---

## 1. Overall Architecture

The system follows a standard **Django MTV (Model-Template-View)** architecture with three main layers:

- **Frontend Layer**: HTML templates styled with Bootstrap, interactive maps using Leaflet.js with OpenStreetMap, and real-time charts using Chart.js. The browser accesses the device camera through the JavaScript getUserMedia API and sends video frames to the backend for processing.

- **Backend Layer**: Django receives frame data via AJAX requests, passes each frame through the ML detection pipeline, and returns annotated results. It also handles saving anomaly records, managing detection sessions, and serving aggregated statistics.

- **Data Layer**: MySQL stores all anomaly records, detection session metadata, and daily aggregated statistics. The ML models (YOLO weights) are stored on the filesystem and loaded into memory when the server starts.

---

## 2. Django App Structure

The project contains one Django app called **detector**. Inside this app, the files are organized into these logical groups:

- **models.py** — Defines three database tables: Anomaly (stores each detected pothole or speed breaker with coordinates, type, severity, confidence, and resolution status), DetectionSession (tracks each time a user starts and stops a live detection run), and DailyStats (pre-computed daily counts for fast dashboard loading).

- **views.py** — Contains one view function per page (home, live detection, map, dashboard, history) plus separate API endpoint functions that return JSON for AJAX calls (saving anomalies, fetching markers, resolving anomalies, starting/stopping sessions, and loading chart data).

- **urls.py** — Maps each URL path to its corresponding view. Page routes return rendered HTML templates. API routes return JSON responses.

- **admin.py** — Registers all three models with the Django admin panel so that administrators can view, filter, search, and manually update anomaly records.

- **ml_utils folder** — A Python package containing three modules: one for pothole detection, one for speed breaker detection, and one frame processor that coordinates both detectors on each incoming frame.

---

## 3. Database Schema Design

### Anomaly Table
Each row represents one detected road anomaly. The fields include:

- **anomaly_type**: Enum with three values — pothole, speed_breaker, damaged_surface
- **severity**: Enum with four levels — low, medium, high, critical
- **latitude and longitude**: Floating point numbers capturing the GPS location at the moment of detection
- **detected_at**: Timestamp of when the anomaly was found
- **frame_image**: Optional image file path showing the annotated detection frame
- **is_verified**: Boolean flag, defaults to false, can be set by an admin
- **is_resolved**: Boolean flag tracking whether the road has been repaired
- **confidence_score**: Float from 0 to 1 indicating how certain the ML model was
- **road_name and city**: Text fields for identifying the location

### DetectionSession Table
Each row tracks one continuous detection run:

- **session_id**: Unique identifier generated from timestamp
- **started_at and ended_at**: Start and stop timestamps
- **total_frames_processed**: Integer counter incremented per frame
- **total_anomalies_found**: Counter incremented only when a frame contains a detection
- **route start and end coordinates**: Latitude and longitude pairs for the beginning and end of the session

### DailyStats Table
A summary table that gets recalculated each time an anomaly is saved:

- **date**: Unique date field (one row per day)
- **Separate count columns** for potholes, speed breakers, and damaged surfaces
- **total_anomalies**: Sum of all three type counts
- **resolved_count**: How many of that day's anomalies have been marked resolved

---

## 4. ML Detection Pipeline

### Model Loading
When the Django server starts, both the pothole detection model and the speed breaker detection model are loaded into memory from stored YOLO weight files. This happens once at startup to avoid reloading on every request.

### Primary Detection (YOLO)
Each model is a fine-tuned YOLOv8 nano model trained on custom datasets of road images. When a frame arrives, it is passed directly to both models. Each model returns bounding box coordinates and a confidence score for every detected object.

### Fallback Detection (OpenCV)
If the YOLO models are not available (for example, during development without trained weights), the system falls back to traditional computer vision methods:

- **Pothole fallback**: Converts the frame to grayscale, applies Gaussian blur, uses inverse binary thresholding to isolate dark regions, finds contours, and filters by area and aspect ratio to identify pothole-like shapes.

- **Speed breaker fallback**: Crops the bottom 40 percent of the frame (the road area closest to the vehicle), applies Canny edge detection, and uses the Hough line transform to find strong horizontal lines that indicate a speed breaker.

### Frame Processing Flow
The frame processor receives a base64-encoded image from the frontend, decodes it into a NumPy array, runs both detectors, draws colored bounding boxes with labels on the frame, encodes the annotated frame back to base64, and returns both the detections list and the annotated image to the frontend.

---

## 5. Page-by-Page Functionality

### Home Page
Displays a summary of the system. Shows four statistic cards at the top (total anomalies, unresolved count, pothole count, speed breaker count). Below that, a list of the five most recently detected unresolved anomalies. At the bottom, three action buttons linking to the live detection page, the map page, and the dashboard.

### Live Detection Page
This is the core interactive page. When the user clicks "Start Detection," the browser requests camera access. The live video feed appears in a video element. Simultaneously, the page requests GPS permission to track the user's location.

Every few hundred milliseconds, the page captures the current video frame as a base64 string and sends it to the backend via an AJAX POST request. The backend runs the detection pipeline and returns the annotated frame plus a list of any anomalies found.

The frontend displays the annotated frame on a canvas overlay. If any anomaly is detected, the system automatically sends another AJAX request to save the anomaly record (type, coordinates, confidence, severity) to the MySQL database. A detection log panel on the side of the page lists all detections in real time with timestamps.

When the user clicks "Stop Detection," a final AJAX call ends the detection session and the camera stream stops.

### Map Page
A full-width interactive map rendered by Leaflet.js using OpenStreetMap tiles. On page load, an AJAX request fetches all unresolved anomalies from the backend as a JSON array. The JavaScript then iterates through the list and places a marker on the map for each anomaly.

Marker colors differentiate anomaly types: red for potholes, yellow for speed breakers. Clicking any marker opens a popup showing the anomaly type, severity level, confidence score, road name, detection date, and a "Mark Resolved" button.

The page also sets an auto-refresh interval that re-fetches the anomaly list every ten seconds, so if a detection is happening on another device or tab, the map updates without a manual page reload.

### Dashboard Page
Contains four Chart.js visualizations and summary cards. On page load, a single AJAX request fetches all aggregated statistics from the backend.

- **Bar chart**: Shows the count of each anomaly type (potholes vs speed breakers vs damaged surfaces)
- **Line chart**: Shows the daily detection trend over the last 30 days
- **Doughnut chart**: Shows the distribution of severity levels (low, medium, high, critical)
- **Horizontal bar chart**: Shows the top 10 cities or roads with the most anomalies

Summary cards show total anomalies, resolved count, unresolved count, and the resolution rate percentage.

### History Page
A full table listing every anomaly ever recorded, sorted newest first. Each row shows the ID, type, severity, coordinates, road name, city, detection date, and resolution status.

The page includes dropdown filters for anomaly type, severity, and status. A text search field allows filtering by road name. Each row has an action button to toggle the resolved status. A "Export CSV" button at the top triggers a server-side CSV download of the filtered results.

---

## 6. Frontend-Backend Communication

All real-time interactions use **AJAX with the Fetch API**. The frontend never reloads the page during detection or map updates. Every API endpoint returns a JSON response with a consistent structure containing a status field and either a data or message field.

The camera feed never leaves the browser as a raw stream. Instead, individual frames are captured, encoded as base64 strings, and sent as JSON in POST request bodies. The backend processes one frame at a time and returns results synchronously within the same request-response cycle.

For production scale, this synchronous approach would be replaced with a WebSocket connection or a task queue, but for the initial implementation, the AJAX polling approach keeps the architecture simple and debuggable.

---

## 7. Geolocation Handling

The browser's Geolocation API provides the user's current latitude and longitude. When detection starts, the page requests a high-accuracy position update. The coordinates are stored in JavaScript variables and attached to every anomaly save request.

If the user denies location permission or if GPS is unavailable, the system logs a warning but continues detection without coordinates. Those anomalies are saved with zero values for latitude and longitude and can be manually updated later through the admin panel.

---

## 8. YOLO Model Training Approach

Training data is collected by recording road videos and extracting frames. Each frame is manually annotated with bounding boxes around potholes or speed breakers using a labeling tool. The annotated dataset is split into 80 percent training and 20 percent validation sets.

The YOLOv8 nano architecture is used because it runs fast enough for near-real-time inference while maintaining acceptable accuracy. Each model is trained for approximately 100 epochs with a 640-pixel input size. After training, the best weights file (highest validation mAP) is exported and placed in the ML utils models directory.

---

## 9. Daily Statistics Aggregation

Rather than running expensive database queries on the anomaly table every time the dashboard loads, the system maintains a pre-computed DailyStats table. Every time a new anomaly is saved, a helper function queries all anomalies for that date, calculates the counts by type and resolution status, and upserts the DailyStats row for that date.

This means the dashboard endpoint only needs to query the small DailyStats table instead of scanning the entire Anomaly table, which improves response time significantly as the dataset grows.

---

## 10. Admin Panel Usage

The Django admin panel serves as the management interface for road authorities or administrators. From the admin panel, a user can:

- View all detected anomalies in a searchable, filterable list
- Filter by type, severity, city, or resolution status
- Manually verify anomalies that the system detected with low confidence
- Mark anomalies as resolved when road repairs are completed
- View all detection sessions with their duration and detection counts
- Monitor daily statistics trends

This eliminates the need to build a separate admin interface and leverages Django's built-in capabilities.

---

## 11. Security Considerations

- The anomaly save endpoint uses CSRF exemption only because it receives JSON from JavaScript rather than form data. In production, a proper CSRF token should be included in the request headers.
- The frame processing endpoint should implement rate limiting to prevent abuse, since processing frames is computationally expensive.
- Image uploads (detected frames) should be validated for file type and size before saving to prevent disk exhaustion.
- The MySQL database user should have only the permissions needed (SELECT, INSERT, UPDATE, DELETE on the application database) and not full root access.
- The Django SECRET_KEY and database credentials are stored in a .env file that is excluded from version control.

---

## 12. Production Deployment Strategy

The recommended deployment stack is **Nginx as reverse proxy** in front of **Gunicorn running the Django WSGI application**, with **MySQL on the same server or a separate database server**.

Key production changes:

- Set DEBUG to False and restrict ALLOWED_HOSTS to the actual domain
- Use Nginx to serve static files and media files directly, bypassing Django
- Move the frame processing to an asynchronous task queue (Celery with Redis) so that detection requests do not block the main Django worker processes
- Store active detection sessions in Redis cache instead of an in-memory Python dictionary
- Use a process manager like Supervisor or systemd to keep Gunicorn and Celery running
- Set up MySQL with automatic daily backups

---

## 13. Scalability Path

As the system grows, the following upgrades would be needed:

- **Frame processing**: Move from synchronous AJAX to WebSocket connections using Django Channels, so the browser maintains a persistent connection and frames flow in both directions without HTTP overhead
- **ML inference**: Deploy the YOLO models as separate microservices using FastAPI or TorchServe, allowing horizontal scaling of inference independent of the Django application
- **Database**: Add database indexes on latitude, longitude, and detected_at columns. For large-scale map queries, consider using a spatial database extension like MySQL Spatial or switching to PostGIS
- **Map performance**: For thousands of markers, replace individual Leaflet markers with a cluster approach or server-side tile rendering to avoid browser slowdown
- **Storage**: Move detected frame images to cloud object storage (S3 or equivalent) instead of local filesystem

---

## 14. User Flow Summary

1. User opens the home page and sees a system overview with current statistics
2. User navigates to the live detection page and clicks start
3. Browser activates the camera and GPS
4. Video frames are continuously sent to the backend for analysis
5. When a pothole or speed breaker is detected, the bounding box appears on screen and the location is automatically saved to the database
6. User stops detection and navigates to the map page
7. The map loads with all previously detected anomalies shown as colored markers
8. User navigates to the dashboard to view charts and trends
9. An administrator reviews detections in the admin panel and marks repaired roads as resolved
10. Next time the user opens the map, resolved anomalies no longer appear, keeping the map current