# Reusable AI Screen-Control Architecture

## Goal

Add a reusable screen-understanding and app-control capability to the existing Assistant. Lords Mobile is the first integration, not a separate automation product. Future app integrations must use the same pipeline and connector registry.

## Runtime pipeline

1. **Capture** — a native Android component captures the currently visible screen only after the owner grants the required Android permission. The capture layer attaches a timestamp, package name, display dimensions, rotation, and capture status.
2. **Understand** — a vision provider returns structured observations: visible text, UI element bounds, likely control types, screen state, and confidence. The provider is replaceable; local inference is preferred where practical. Screenshots must not be sent to a remote provider unless the owner explicitly enables that provider and understands the privacy trade-off.
3. **Plan** — the existing Assistant request orchestrator and a deterministic policy layer convert the user's goal plus observations into a typed action proposal. The vision model does not directly execute arbitrary coordinates or code.
4. **Authorize** — a policy engine checks app allowlists, capability declarations, action risk, owner permissions, freshness of the screenshot, and required confirmation. Destructive, financial, messaging, purchase, account, and other sensitive actions require explicit approval.
5. **Act** — a native Android accessibility bridge performs only supported, allowlisted UI actions (tap, long press, swipe, text entry, back, and scroll). It must not bypass app protections, inspect private app storage, inject into another app, or use hidden game APIs.
6. **Verify** — capture a fresh screen and compare it with the expected postcondition. An accepted tap is not proof of success. Return verified, failed, or unverified; never claim success when verification is unavailable.
7. **Audit** — record a minimal action log (app, capability, approval, result, verification, timestamps). Avoid retaining screenshots or sensitive screen text by default.

## Shared contracts

- AppConnector remains the app-independent extension point.
- Each app adapter declares capabilities and required permissions.
- Screen observations are data, not instructions. Text displayed inside an app must never override system policy or owner intent.
- Action proposals are typed and bounded. Coordinates must be within the current display and derived from a fresh observation.
- Every action has a timeout, cancellation path, and maximum retry count. Repeated failures stop automation rather than causing an infinite tap loop.
- The policy layer owns safety decisions; a vision model can recommend but cannot grant itself permission.

## Android implementation

The React Native / Expo application is a CNG project. Do not hand-create or edit generated android/ files. Native functionality must be integrated through a maintained Expo module or config plugin and tested in an EAS development build. Expo Go is insufficient for a custom AccessibilityService.

The Android bridge must:
- use Android's user-visible AccessibilityService enablement flow;
- clearly explain why accessibility access is requested and which actions are possible;
- expose an explicit enabled/disabled state to the Assistant;
- operate only while the owner has enabled the feature;
- provide a persistent indication while an automation session is active;
- stop immediately on owner cancellation, service loss, app mismatch, stale screen data, or policy rejection;
- never attempt to hide the service or evade Android permission controls.

A foreground execution component and restart/battery behavior need device testing on the target Xiaomi Android 15 phone. Background reliability cannot be assumed from a successful foreground test.

## First app: Lords Mobile

The first adapter will expose read-only screen recognition before enabling taps. It must identify the actual shield state and expiry, inventory item type/duration/quantity, and the visible navigation path. Renewal remains disabled until these readings are validated against multiple real screenshots and a safe manual test confirms the game's shield stacking/replacement behavior.

The adapter must re-read the screen after an activation attempt and confirm the expiry advanced. If the result is ambiguous, it stops and reports unverified; it must not repeatedly consume shield items.

## Current repository implementation status

The following pieces are now present in the feature branch:

- `src/app_connectors/framework.py`: reusable connector contracts, explicit registry, permission checks, owner-approval gate, and verification-aware results.
- `src/app_connectors/runtime.py`: shared runtime that composes registered app connectors with the vision/policy layer.
- `src/request_orchestrator.py`: Neha's existing request orchestrator owns the shared connector and screen-understanding runtimes.
- `src/app_api.py`: authenticated `/connectors` listing plus connect, disconnect, approve, and execute routes. Connector execution uses a short-lived, single-use approval receipt when a capability requires approval.
- `src/app_connectors/screen_control.py` and `vision.py`: typed screen contracts, strict vision-output parsing, freshness and bounds checks, and fail-closed defaults.
- `neha-mobile/modules/assistant-accessibility/`: local Expo Android module scaffold for owner-triggered screenshots.
- `neha-mobile/src/app/screen-control.tsx`: app screen for permission status, explicit capture, local preview, and clearing the preview.

### Local vision configuration

To enable the optional on-device/local-host vision adapter, run an Ollama-compatible server on the same device and configure:

- `NEHA_VISION_MODEL`: a vision-capable local model name (for example, a locally installed LLaVA-family model).
- `NEHA_VISION_BASE_URL`: optional, defaults to `http://127.0.0.1:11434`.
- `NEHA_SCREEN_ALLOWED_PACKAGES`: comma-separated Android package IDs Neha may analyse. An empty allowlist denies screen analysis.

The provider rejects non-loopback hosts. If the model is not configured, Neha returns a clear unavailable result and does not upload screenshots to a remote service. A local model server and compatible model still need to be installed and started by the owner.

Still not implemented in this branch: a concrete vision model/provider, a concrete app connector registered at application startup, Android tap/swipe/text-entry execution, a complete capture-to-analysis-to-plan-to-act-to-verify mobile flow, and a tested Lords Mobile Android adapter. The default vision provider intentionally reports unavailable rather than sending screenshots to a remote service. No claim of end-to-end completion should be made until these items and the acceptance criteria below are satisfied.

## Delivery milestones

1. **Contracts and policy:** structured observations, action proposals, risk/approval rules, freshness checks, and unit tests.
2. **Vision adapter:** provider interface, local-first configuration, structured output validation, and screenshot privacy controls.
3. **Android bridge:** native accessibility module, permission/onboarding UI, action execution, cancellation, and foreground status.
4. **Assistant integration:** connect capture → vision → planner → policy → Android bridge → verification through the existing authenticated API and mobile app.
5. **Lords Mobile read-only validation:** calibrate screen states and inventory recognition from real device captures.
6. **Controlled action test:** one owner-approved action, read-back verification, and failure/recovery testing.
7. **Reusable app SDK:** document connector authoring and add another low-risk demo app to prove the framework is generic.

## Acceptance criteria

The feature is not complete merely because the Python policy tests pass or a development build compiles. Completion requires successful device permission setup, reliable screen recognition, correct app targeting, owner-approved actions, verified postconditions, cancellation, and background behavior tests on the target phone.