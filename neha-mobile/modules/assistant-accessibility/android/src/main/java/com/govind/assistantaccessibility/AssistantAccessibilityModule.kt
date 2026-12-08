package com.govind.assistantaccessibility

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.ComponentName
import android.content.Intent
import android.view.accessibility.AccessibilityManager
import android.util.Base64
import expo.modules.kotlin.Promise
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

private const val TERMUX_PACKAGE = "com.termux"
private const val TERMUX_SERVICE = "com.termux.app.RunCommandService"
private const val TERMUX_ACTION = "com.termux.RUN_COMMAND"
private const val TERMUX_HOME = "/data/data/com.termux/files/home"
private const val TERMUX_BASH = "/data/data/com.termux/files/usr/bin/bash"
private const val NEHA_PROJECT = "$TERMUX_HOME/My--ai--assistant-"
private const val NEHA_START_SCRIPT = "$NEHA_PROJECT/scripts/start_neha_backend.sh"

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

    AsyncFunction("startBackend") {
      val context = appContext.reactContext ?: throw IllegalStateException("Android context unavailable.")
      val intent = Intent(TERMUX_ACTION).apply {
        setClassName(TERMUX_PACKAGE, TERMUX_SERVICE)
        putExtra("com.termux.RUN_COMMAND_PATH", TERMUX_BASH)
        putExtra("com.termux.RUN_COMMAND_ARGUMENTS", arrayOf(NEHA_START_SCRIPT))
        putExtra("com.termux.RUN_COMMAND_WORKDIR", NEHA_PROJECT)
        putExtra("com.termux.RUN_COMMAND_BACKGROUND", true)
        putExtra("com.termux.RUN_COMMAND_COMMAND_LABEL", "Start Neha backend")
        putExtra("com.termux.RUN_COMMAND_COMMAND_DESCRIPTION", "Starts the local Neha API if it is not already running.")
      }
      val started = context.startService(intent)
      if (started == null) {
        throw IllegalStateException("Termux did not accept the backend startup request. Check that Termux is installed and RUN_COMMAND permission is granted.")
      }
      mapOf("submitted" to true, "service" to started.className)
    }

    // Expo's Promise bridge handles the asynchronous Android screenshot callback.
    // This avoids calling Kotlin coroutine suspension from a non-suspending module block.
    AsyncFunction("captureScreen") { promise: Promise ->
      val service = AssistantAccessibilityService.current()
      if (service == null) {
        promise.reject(
          "ERR_ACCESSIBILITY_NOT_CONNECTED",
          "Enable Assistant screen capture in Android Accessibility settings first.",
          null
        )
      } else {
        service.captureOnce { result ->
          result.fold(
            onSuccess = { capture ->
              promise.resolve(
                mapOf(
                  "base64" to Base64.encodeToString(capture.png, Base64.NO_WRAP),
                  "mimeType" to "image/png",
                  "width" to capture.width,
                  "height" to capture.height,
                  "packageName" to capture.packageName,
                  "capturedAt" to java.time.Instant.now().toString()
                )
              )
            },
            onFailure = { error ->
              promise.reject(
                "ERR_SCREEN_CAPTURE",
                error.message ?: "Android screenshot capture failed.",
                error
              )
            }
          )
        }
      }
    }
  }
}
