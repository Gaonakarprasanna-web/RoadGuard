# Step-by-Step Prompts to Complete the Django Project

This file converts the workflow in `WORK FLOW.md` into a practical sequence of prompts you can give to an AI coding assistant to build the project step by step.

Use the prompts in order. After each step is completed, test it before moving to the next one.

## How to Use

1. Start with Prompt 1.
2. Give one prompt at a time to your coding assistant.
3. Review the generated code and run the project after each major step.
4. If a step is already done, skip to the next prompt.
5. If needed, ask the assistant to "update existing code only" instead of creating new files from scratch.

## Prompt 1: Create the Django Project Structure

```text
Create a Django project for a road anomaly detection system using MySQL. Set up the project structure with apps for core pages, anomaly management, live detection, dashboard analytics, and ML utilities. Add a clean settings.py configuration that reads database credentials and secret values from a .env file. Also prepare static and templates directories.
```

## Prompt 2: Configure Environment and Database

```text
Set up Django to use MySQL with environment variables from a .env file. Create the required configuration for database connection, installed apps, static files, media files, and template directories. Add python-dotenv or django-environ support if needed, and show me the exact .env.example format.
```

## Prompt 3: Create Core Models

```text
Create Django models for this project:

1. Anomaly
2. DetectionSession
3. DailyStats

The Anomaly model should support anomaly type, latitude, longitude, confidence score, severity, road name, city, detected_at, is_resolved, is_verified, and optional annotated frame image.

The DetectionSession model should store start time, end time, start coordinates, end coordinates, and session status.

The DailyStats model should store aggregated stats by date, anomaly type, and resolution status.

Add useful __str__ methods, indexes where appropriate, and generate admin registration code.
```

## Prompt 4: Create and Run Migrations

```text
Generate Django migrations for all current models and make sure the database schema is ready for MySQL. Also review the models for any field issues, missing defaults, or relationships that should be improved before migration.
```

## Prompt 5: Build the Home Page

```text
Create the home page for the Django project. The page should load from the root URL `/` and display:

1. Total anomalies
2. Total unresolved anomalies
3. Five most recent unresolved anomalies
4. Quick action buttons to start detection and open the map

Create the view, URL route, and home.html template with clean styling and responsive layout.
```

## Prompt 6: Set Up Base Layout and Shared Templates

```text
Create a reusable base.html layout for the project with navigation links for Home, Live Detection, Map, Dashboard, History, and Admin. Add a consistent design system for colors, buttons, cards, tables, and responsive layout. Keep the structure easy to extend for later pages.
```

## Prompt 7: Add ML Utility Module

```text
Create an ml_utils package for pothole and speed breaker detection. The module should support loading YOLO model weights if available and fallback OpenCV-based detection if weight files are missing. Organize the code into clear components such as detector classes and helper utilities. Make the design production-friendly and easy to test.
```

## Prompt 8: Create the Frame Processor

```text
Build a FrameProcessor module that accepts a Base64 image from the frontend, decodes it into an OpenCV or NumPy image, sends it to pothole and speed breaker detectors, collects detection results, draws bounding boxes and labels, and returns an annotated Base64 image plus structured detection metadata in JSON-friendly format.
```

## Prompt 9: Build Detection Session APIs

```text
Create backend APIs for starting and stopping live detection sessions:

1. POST /api/detection/start/
2. POST /api/detection/stop/

The start API should create a DetectionSession record using the user's current GPS coordinates.
The stop API should update the same session with end time and final coordinates.

Use Django views, URL routes, validation, and JSON responses. Make the implementation safe and clear.
```

## Prompt 10: Build Frame Processing API

```text
Create a Django API endpoint that receives a Base64 video frame from the frontend, sends it to the FrameProcessor, and returns:

1. Annotated image as Base64
2. List of detected anomalies
3. Confidence scores
4. Bounding box details

Add validation and error handling for missing or malformed frames.
```

## Prompt 11: Build Anomaly Save API

```text
Create a POST API at /api/anomaly/save/ that receives anomaly type, latitude, longitude, confidence score, severity, and any other needed metadata from the frontend. Save the anomaly in the database and then update the DailyStats table for the current date. Include proper validation, clean JSON responses, and helper functions for stats updates.
```

## Prompt 12: Create the Live Detection Page

```text
Build the live detection page and frontend logic. The page should:

1. Request camera permission using getUserMedia
2. Request GPS location from the browser
3. Start a detection session using the backend API
4. Continuously capture frames from the video feed
5. Send frames to the backend for analysis
6. Show the annotated frame returned by the backend
7. Save anomalies when detections are found
8. Show an on-screen detection log
9. Stop the session cleanly when the user clicks Stop Detection

Create the template, JavaScript, backend view integration, and a clean responsive UI.
```

## Prompt 13: Add Error Handling to Live Detection

```text
Improve the live detection workflow with strong error handling and user feedback. Handle cases such as:

1. Camera permission denied
2. GPS unavailable
3. Invalid frame payload
4. ML model not loaded
5. Backend request failure
6. Session stop failure

Show clear frontend messages and safe backend responses.
```

## Prompt 14: Create the Map Page

```text
Build the `/map/` page using Leaflet.js and OpenStreetMap. The page should load unresolved anomalies from a backend API and show color-coded markers:

1. Red for potholes
2. Yellow for speed breakers

Each marker popup should display road name, severity, confidence, date, and a resolve action. Create the Django view, template, API integration, and frontend logic.
```

## Prompt 15: Create the Anomalies Map API

```text
Create a GET API at /api/anomalies/ that returns all unresolved anomalies as JSON for the map view. Include id, type, latitude, longitude, severity, confidence, road name, city, and detected date. Make the response lightweight and easy for JavaScript to consume.
```

## Prompt 16: Add Resolve Anomaly API

```text
Create a POST API at /api/anomaly/<id>/resolve/ that marks an anomaly as resolved. Make sure the API updates the database safely and returns a clear JSON response. If DailyStats depends on resolved/unresolved counts, update the stats accordingly.
```

## Prompt 17: Add Map Auto-Refresh

```text
Enhance the map page so it automatically refreshes unresolved anomalies every 10 seconds without reloading the page. Update markers dynamically and remove markers that have been resolved.
```

## Prompt 18: Build the Dashboard Page

```text
Create the `/dashboard/` page using Chart.js. The page should display:

1. Bar chart for anomaly counts by type
2. Line chart for anomaly counts by date over the last 30 days
3. Doughnut chart for severity distribution
4. Horizontal bar chart for top 10 cities
5. Summary cards for total, resolved, unresolved, and resolution rate

Create the template, frontend JavaScript, and backend integration.
```

## Prompt 19: Create Dashboard Stats API

```text
Create a GET API at /api/dashboard/stats/ that returns all data needed by the dashboard charts and summary cards in a single JSON payload. Use efficient Django ORM queries and structure the response for easy Chart.js usage. If DailyStats should be used for performance, design the API around that.
```

## Prompt 20: Build the History Page

```text
Create the `/history/` page to display anomalies in a table ordered by latest first. Add support for filtering by anomaly type through a query parameter like `?type=pothole`. Use Django views, templates, and clean table styling with responsive support.
```

## Prompt 21: Add CSV Export

```text
Add CSV export functionality to the history page. The export should respect any active filters and download the anomaly records as a CSV file using a Django HTTP response with the proper Content-Disposition header.
```

## Prompt 22: Add Status Toggle from History

```text
Add a POST action on the history page to toggle an anomaly's resolved status. Update the database safely, keep the UX simple, and make sure the table reflects the new status after the action completes.
```

## Prompt 23: Configure Django Admin

```text
Configure Django admin for the Anomaly, DetectionSession, and DailyStats models. Add useful list displays, search fields, filters, ordering, and detail views. Make it easy for an admin to review anomalies, verify detections, and mark anomalies as resolved.
```

## Prompt 24: Support Annotated Frame Storage

```text
Add support for saving annotated detection frames as image files linked to anomaly records. Configure Django media settings, file storage paths, and model fields. Make the image visible in Django admin and available for later review.
```

## Prompt 25: Add Security and Validation Improvements

```text
Review the project and improve security and validation for all APIs and pages. Address CSRF handling, invalid input, missing session data, unauthorized resolve actions, bad coordinates, malformed Base64 payloads, and safe error responses. Keep the implementation practical for a Django project.
```

## Prompt 26: Add Tests

```text
Create automated tests for the Django project. Cover models, key views, APIs, detection session flow, anomaly save flow, resolve flow, dashboard stats API, and history filtering/export. Use Django's testing tools and keep the tests maintainable.
```

## Prompt 27: Optimize Performance

```text
Review the project for performance bottlenecks and improve it where appropriate. Focus on frame processing flow, anomaly save frequency, dashboard query efficiency, map refresh behavior, and database indexes. Explain the reasoning for each optimization and update the code carefully.
```

## Prompt 28: Prepare Production Deployment

```text
Prepare this Django project for production deployment. Add production-friendly settings for Gunicorn, static files, media files, allowed hosts, environment-based configuration, logging, and MySQL reliability. Provide a deployment checklist and required files if needed.
```

## Prompt 29: Write Project Documentation

```text
Create complete documentation for this Django project, including:

1. Project overview
2. Setup instructions
3. Environment variables
4. Database setup
5. How live detection works
6. API reference
7. Dashboard and map features
8. Admin workflow
9. Testing instructions
10. Deployment notes

Write it in a professional README format.
```

## Prompt 30: Final Review Prompt

```text
Review the full Django road anomaly detection project against these requirements:

1. Home dashboard works
2. Live detection session flow works
3. Frame processing API works
4. Anomaly save flow works
5. Map view works with refresh
6. Resolve flow works
7. Dashboard analytics work
8. History filter and CSV export work
9. Admin workflow works
10. Error handling is reasonable
11. Tests cover important flows

List missing pieces, bugs, architecture risks, and recommended final fixes in order of priority.
```

## Suggested Build Order

1. Project setup
2. Database and models
3. Home page and base layout
4. ML utilities and frame processor
5. Detection APIs and live detection page
6. Anomaly saving and stats update
7. Map and resolve flow
8. Dashboard analytics
9. History and CSV export
10. Admin improvements
11. Security, testing, optimization, deployment, and documentation

## Note

Some implementation details in `WORK FLOW.md` are high-level and may need refinement while building, especially around:

- session tracking
- ML model loading
- synchronous vs asynchronous processing
- dashboard data source
- performance under repeated frame uploads

If you want, I can also create a second file with:

1. beginner-friendly prompts, or
2. prompts specifically for ChatGPT/Codex in shorter copy-paste format.
