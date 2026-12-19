# Stage 5 — Android native device verification

## Purpose

Verify that the Android accessibility bridge works on a real device, beyond compiling and resolving Expo autolinking.

## Build under test

The Neha CI workflow uploads `neha-android-debug-apk` after a successful Android debug build. Download the artifact from the latest successful run and install `app-debug.apk` on the test phone.

This is a debug build for testing, not a production release.

## Device requirements

- Android 11 (API 30) or newer for the screenshot API.
- Install the debug APK built by the current branch.
- Neha backend running and reachable from the phone for the optional local-vision analysis test.
- Owner signed in to the mobile app before sending a screenshot to the backend.

## Test procedure

Use a harmless screen such as the phone home screen or a blank test page. Do not capture banking, medical, password, private-message, or other sensitive screens.

1. Open Neha and navigate to **Screen control**.
2. Confirm the native module reports **Available**.
3. Confirm accessibility permission initially reports its actual state.
4. Tap **Open Android accessibility settings**.
5. Enable **Assistant screen capture** only if you agree to grant this permission.
6. Return to Neha. Confirm the screen refreshes and reports **Enabled** and **Connected**.
7. Tap **Capture screen now**. Confirm a screenshot preview appears with dimensions and foreground package name.
8. Confirm capture does not happen automatically when opening the screen or refreshing status.
9. If the backend is running and the owner is signed in, tap **Ask Neha to understand this screen**. Confirm the backend returns an observation and that no device action is performed.
10. Tap **Clear screenshot from this screen** and confirm the preview disappears.
11. Disable the accessibility service in Android settings. Return to Neha and confirm status changes to disabled/disconnected and capture is unavailable.

## Pass criteria

- Native module is available in the installed development build.
- Android reports the service enabled only after the owner enables it in Settings.
- Service connection status updates when entering/leaving Settings.
- Capture succeeds only after an explicit tap and while the service is connected.
- Screenshot dimensions and foreground package are populated.
- Unsupported Android versions and capture failures produce a clear error.
- Screen analysis requires an authenticated owner session and does not trigger actions.
- Clearing the preview removes it from the current screen.

## Result record

Record the phone model, Android version, app build commit, each test as Pass/Fail/Blocked, and any error text. Do not include screenshots of private content or secrets in the report.

## Current verification boundary

GitHub CI proves TypeScript checks, Expo prebuild/autolinking, and Android compilation. It does not prove the accessibility permission flow or screenshot callback on a physical phone. Those remain pending until this checklist is completed on-device.
