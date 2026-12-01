package com.govind.assistantaccessibility

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.ComponentName
import android.content.Intent
import android.view.accessibility.AccessibilityManager
import android.util.Base64
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine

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

    AsyncFunction("captureScreen") {
      val service = AssistantAccessibilityService.current()
        ?: throw IllegalStateException("Enable Assistant screen capture in Android Accessibility settings first.")
      val capture = suspendCancellableCoroutine<AssistantAccessibilityService.Capture> { continuation ->
        service.captureOnce { result ->
          result.fold(
            onSuccess = { if (continuation.isActive) continuation.resume(it) },
            onFailure = { if (continuation.isActive) continuation.resumeWithException(it) }
          )
        }
      }
      mapOf(
        "base64" to Base64.encodeToString(capture.png, Base64.NO_WRAP),
        "mimeType" to "image/png",
        "width" to capture.width,
        "height" to capture.height,
        "packageName" to capture.packageName,
        "capturedAt" to java.time.Instant.now().toString()
      )
    }
  }
}
