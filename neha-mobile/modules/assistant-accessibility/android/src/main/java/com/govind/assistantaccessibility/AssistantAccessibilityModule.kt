package com.govind.assistantaccessibility

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.ComponentName
import android.content.Intent
import android.util.Base64
import android.view.accessibility.AccessibilityManager
import expo.modules.kotlin.Promise
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class AssistantAccessibilityModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("AssistantAccessibility")

    AsyncFunction("getStatus") {
      val context = appContext.reactContext ?: throw IllegalStateException("Android context unavailable.")
      val manager = context.getSystemService(AccessibilityManager::class.java)
      val component = ComponentName(context, AssistantAccessibilityService::class.java)
      val enabled = manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
        .any { component == ComponentName(it.resolveInfo.serviceInfo.packageName, it.resolveInfo.serviceInfo.name) }
      mapOf(
        "supported" to true,
        "enabled" to enabled,
        "connected" to (AssistantAccessibilityService.current() != null)
      )
    }

    AsyncFunction("openAccessibilitySettings") {
      val context = appContext.reactContext ?: throw IllegalStateException("Android context unavailable.")
      context.startActivity(Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    AsyncFunction("captureScreen") { promise: Promise ->
      val service = AssistantAccessibilityService.current()
      if (service == null) {
        promise.reject("ERR_ACCESSIBILITY_NOT_CONNECTED", "Enable Neha screen control in Android Accessibility settings first.", null)
      } else {
        service.captureOnce { result ->
          result.fold(
            onSuccess = { capture ->
              promise.resolve(mapOf(
                "base64" to Base64.encodeToString(capture.png, Base64.NO_WRAP),
                "mimeType" to "image/png",
                "width" to capture.width,
                "height" to capture.height,
                "packageName" to capture.packageName,
                "capturedAt" to java.time.Instant.now().toString()
              ))
            },
            onFailure = { error ->
              promise.reject("ERR_SCREEN_CAPTURE", error.message ?: "Android screenshot capture failed.", error)
            }
          )
        }
      }
    }

    // These are direct, one-shot device actions. The app must obtain explicit
    // owner confirmation before invoking them. No text fields or UI nodes are read.
    AsyncFunction("tap") { x: Double, y: Double, promise: Promise ->
      val service = AssistantAccessibilityService.current()
      if (service == null) {
        promise.reject("ERR_ACCESSIBILITY_NOT_CONNECTED", "Enable Neha screen control first.", null)
      } else {
        service.tapOnce(x.toFloat(), y.toFloat()) { result ->
          result.fold(
            onSuccess = { promise.resolve(mapOf("completed" to true, "verified" to false)) },
            onFailure = { error -> promise.reject("ERR_SCREEN_TAP", error.message ?: "Tap failed.", error) }
          )
        }
      }
    }

    AsyncFunction("swipe") { startX: Double, startY: Double, endX: Double, endY: Double, durationMs: Double, promise: Promise ->
      val service = AssistantAccessibilityService.current()
      if (service == null) {
        promise.reject("ERR_ACCESSIBILITY_NOT_CONNECTED", "Enable Neha screen control first.", null)
      } else {
        service.swipeOnce(startX.toFloat(), startY.toFloat(), endX.toFloat(), endY.toFloat(), durationMs.toLong()) { result ->
          result.fold(
            onSuccess = { promise.resolve(mapOf("completed" to true, "verified" to false)) },
            onFailure = { error -> promise.reject("ERR_SCREEN_SWIPE", error.message ?: "Swipe failed.", error) }
          )
        }
      }
    }

    AsyncFunction("goBack") { promise: Promise ->
      val service = AssistantAccessibilityService.current()
      if (service == null) {
        promise.reject("ERR_ACCESSIBILITY_NOT_CONNECTED", "Enable Neha screen control first.", null)
      } else if (service.goBackOnce()) {
        promise.resolve(mapOf("completed" to true, "verified" to false))
      } else {
        promise.reject("ERR_SCREEN_BACK", "Android did not perform Back.", null)
      }
    }
  }
}
