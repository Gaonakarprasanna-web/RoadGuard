# RoadGuard

RoadGuard is a crowd-sourced road safety system built on the current Django + Leaflet stack with a React Native mobile companion scaffold.

## Current System

- `Django` backend for anomaly storage, detection session tracking, dashboard stats, and map APIs
- `Leaflet` web frontend for shared anomaly map, route planning, route warnings, and voice alerts
- `React Native` scaffold for a mobile companion that can consume the same APIs

## Live Features in This Repo

- Detect road anomalies from live camera frames or uploaded images
- Save anomaly records with latitude, longitude, type, severity, and confidence
- Share unresolved anomalies across users through `/api/anomalies/`
- Show anomalies on a live-updating Leaflet map
- Highlight anomalies near a selected route
- Speak route warnings for nearby potholes

## Main Backend Endpoints

- `POST /api/detection/start/`
- `POST /api/detection/stop/`
- `POST /api/detection/process-frame/`
- `GET /api/anomalies/`
- `POST /api/anomaly/save/`
- `POST /api/anomaly/<id>/resolve/`

## Mobile Companion

The `mobile_app/` folder contains a lightweight Expo/React Native scaffold with:

- anomaly feed screen
- upload detection screen
- shared API client
- configurable backend base URL

## Suggested Next Upgrade

- replace the demo detector in `detection/ml_utils/` with a real AI pothole model
- connect the React Native camera flow to the detection endpoint
- add authenticated user accounts for reputation and anomaly ownership
