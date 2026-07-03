# RoadGuard Mobile

This is a React Native Expo companion app for the Django RoadGuard backend.

## What It Does

- tracks the user's GPS location in the foreground
- shows shared anomalies on a mobile map
- raises nearby hazard alerts within 2 km
- captures a road image from the camera or gallery
- sends frames to `/api/detection/process-frame/`
- saves detected anomalies back to `/api/anomaly/save/`

## Setup

1. Install dependencies:

```bash
npm install
```

2. Update the backend URL in `src/config.js` if needed.

3. Start the app:

```bash
npm start
```

## Notes

- This app uses Expo camera capture, Expo location, Expo speech, and React Native Maps.
- Update `src/config.js` so the mobile device can reach your Django backend over the local network.
- The backend detector is still the current project detector; replacing it with a real trained model will upgrade both web and mobile clients at once.
