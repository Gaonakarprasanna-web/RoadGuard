Complete Workflow of the Django Project
Based on the system documentation, here is the end-to-end operational workflow of the Django project, broken down from server startup to user interaction and data flow.

Phase 1: System Initialization (Server Startup)
The Django development server (or Gunicorn in production) is started.
Django establishes a connection to the MySQL database using credentials from the .env file.
The ml_utils package initializes: the YOLO weight files for pothole and speed breaker detection are loaded into the server's RAM.
If YOLO weight files are missing, the system initializes fallback OpenCV-based detection methods (contour analysis for potholes, Hough line transform for speed breakers).
The server is now ready to accept HTTP requests.
Phase 2: Home Page Access
The user navigates to the root URL (/).
Django routes the request to the home view.
The view queries the MySQL Anomaly table to calculate three metrics: total anomalies, total unresolved anomalies, and the five most recent unresolved anomalies.
Django renders the home.html template, injecting these metrics.
The user sees a summary dashboard with quick-action buttons to start detection or view the map.
Phase 3: Live Detection Workflow (The Core Loop)
This is the most complex phase, involving continuous real-time communication between the browser, Django, and the ML models.

3.1 Session Initialization
The user clicks "Start Detection" on the live detection page.
The browser's JavaScript requests camera access (getUserMedia) and GPS location (Geolocation API).
JavaScript sends a POST request to /api/detection/start/ with the current GPS coordinates.
Django creates a new record in the DetectionSession table (logging the start time and start coordinates) and stores the session ID in memory.
3.2 Continuous Frame Processing Loop
JavaScript captures the current video frame from the camera feed and converts it to a Base64 string.
JavaScript sends this Base64 string to the Django backend via an AJAX POST request.
Django passes the payload to the FrameProcessor.
The FrameProcessor decodes the Base64 string back into a NumPy image array.
The array is sent simultaneously to the PotholeDetector and SpeedBreakerDetector.
The ML models analyze the image and return bounding box coordinates (x1, y1, x2, y2) and a confidence score for any detected objects.
The FrameProcessor draws colored rectangles and text labels onto the image (red for potholes, yellow for speed breakers).
The annotated image is re-encoded to Base64 and sent back to the browser as a JSON response.
3.3 Anomaly Saving (Triggered only on detection)
If the JSON response indicates anomalies were found, JavaScript immediately fires a second POST request to /api/anomaly/save/.
This payload includes the anomaly type, the user's current GPS latitude/longitude, the confidence score, and calculated severity.
Django receives this and inserts a new row into the Anomaly MySQL table.
Immediately after saving, Django triggers the _update_daily_stats helper function.
This helper queries all anomalies for the current date, groups them by type and resolution status, and updates (or creates) a row in the DailyStats table.
The frontend updates the on-screen detection log with the new anomaly details.
3.4 Session Termination
The user clicks "Stop Detection."
JavaScript stops the camera stream and sends a final POST request to /api/detection/stop/ with the final GPS coordinates.
Django updates the corresponding DetectionSession record with the end time and end coordinates, completing the session history.
Phase 4: History and Dashboard Workflow
The user navigates to the history or dashboard pages.
Django queries the Anomaly table for reported road issues and repair status.
Django renders the records as reviewable lists and dashboard summaries.
Users can inspect issue details, export history, and track repair progress.
A popup is bound to each marker containing the road name, severity, confidence, and date.
Auto-Refresh Mechanism: JavaScript sets a 10-second timer. Every 10 seconds, it re-fetches /api/anomalies/. If new anomalies were saved by another user or session, the new markers appear on the map automatically without a page reload.
Resolution Workflow: If a user clicks "Mark Resolved" inside a marker popup, JavaScript sends a POST to /api/anomaly/<id>/resolve/. Django flips the is_resolved boolean to True. On the next 10-second refresh, that marker disappears from the map.
Phase 5: Dashboard Analytics Workflow
The user navigates to /dashboard/.
Django renders the page with four empty <canvas> elements (managed by Chart.js).
On page load, JavaScript sends a single GET request to /api/dashboard/stats/.
Django executes multiple database aggregations:
A Count grouped by anomaly_type.
A Count grouped by date (using TruncDate) for the last 30 days.
A Count grouped by severity.
A Count grouped by city, limited to the top 10.
Django bundles all these aggregated results into a single JSON response.
JavaScript parses the JSON and feeds the arrays into Chart.js:
Type counts populate a Bar Chart.
Daily counts populate a Line Chart.
Severity counts populate a Doughnut Chart.
City counts populate a Horizontal Bar Chart.
Summary stat cards (Total, Resolved, Unresolved, Resolution Rate) are also populated from this same JSON payload. Because the data comes from the pre-computed DailyStats table, the query executes instantly regardless of how many millions of anomalies exist in the main table.
Phase 6: History & Management Workflow
The user navigates to /history/.
The anomaly_history view queries the entire Anomaly table, ordered by detected_at descending.
The data is rendered in a full HTML table.
Filtering: If the user selects "Pothole" from a dropdown, the browser navigates to /history/?type=pothole. Django intercepts the GET parameter, applies a .filter(anomaly_type='pothole') to the queryset, and re-renders the table.
CSV Export: When the user clicks "Export CSV", Django takes the currently filtered queryset, uses a CSV writer to format the rows, and returns an HTTP response with a Content-Disposition: attachment header, triggering a file download in the browser.
Status Toggle: Clicking an action button sends a POST request. Django toggles the is_resolved field in the database and the page reloads to show the updated status.
Phase 7: Administrative Workflow (Django Admin)
An authorized user navigates to /admin/.
The admin views the registered Anomaly model list.
The admin uses the built-in search bar to find a specific road name or uses the sidebar filters to isolate "Critical" severity "Potholes" in a specific "City".
The admin opens a specific anomaly record, reviews the saved annotated frame image, and manually checks the is_verified box if the ML model was correct.
Once road repair crews fix the road, the admin checks the is_resolved box.
Upon saving, this anomaly is permanently removed from the public map view and excluded from unresolved dashboard counts.


