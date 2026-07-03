# RoadGuard Android WebView App

Native Android Studio wrapper for the deployed RoadGuard Django website.

This app does not replace or rebuild the Django backend, database, AI model, APIs, dashboards, map, WhatsApp alert logic, or media storage. It loads the existing RoadGuard deployment in Android WebView and grants the mobile browser capabilities needed by the current site.

## Project Structure

```text
android_webview_app/
  settings.gradle
  build.gradle
  app/
    build.gradle
    src/main/
      AndroidManifest.xml
      java/com/roadguard/webview/MainActivity.java
      res/
        drawable/
        drawable-nodpi/roadguard_brand_logo.png
        values/
        xml/
```

## Website URL

The app currently loads:

```text
https://roadguard.onrender.com
```

To change the deployed endpoint, edit:

```text
app/src/main/res/values/strings.xml
```

and update `roadguard_url`.

## WebView Features Enabled

- JavaScript, cookies, DOM storage, database storage, and WebView cache
- Camera and microphone permission forwarding for live detection pages
- Image/video upload from gallery
- Camera capture from `<input type="file">`
- GPS/geolocation permission forwarding for maps and live tracking
- External link handling for WhatsApp, telephone, and other app links
- Network-aware offline screen with retry
- Android splash/launcher branding using the existing RoadGuard logo

## Android Permissions

Declared in `app/src/main/AndroidManifest.xml`:

- `INTERNET`
- `ACCESS_NETWORK_STATE`
- `CAMERA`
- `RECORD_AUDIO`
- `ACCESS_FINE_LOCATION`
- `ACCESS_COARSE_LOCATION`
- `POST_NOTIFICATIONS`
- `READ_MEDIA_IMAGES`
- `READ_MEDIA_VIDEO`
- `READ_EXTERNAL_STORAGE` for Android 12 and below

## Build in Android Studio

1. Open Android Studio.
2. Choose **File > Open**.
3. Select `android_webview_app`.
4. Wait for Gradle sync to finish.
5. Connect an Android device or start an emulator.
6. Click **Run** to test the app.

## Generate a Debug APK

In Android Studio:

1. Open **Build > Build Bundle(s) / APK(s) > Build APK(s)**.
2. After the build finishes, use the APK from:

```text
app/build/outputs/apk/debug/app-debug.apk
```

## Generate a Signed Release APK

In Android Studio:

1. Open **Build > Generate Signed Bundle / APK**.
2. Select **APK**.
3. Create or select a keystore.
4. Choose the `release` build variant.
5. Finish the wizard.

The signed APK will be generated under:

```text
app/build/outputs/apk/release/
```

## Offline Sync Note

The wrapper preserves WebView storage and cache. Full offline report queueing/synchronization depends on the deployed RoadGuard website/API implementing offline storage or service worker behavior. The Android app is ready to host that behavior without backend changes.
