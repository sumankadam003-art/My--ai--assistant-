package com.govind.assistantaccessibility

import android.accessibilityservice.AccessibilityService
import android.graphics.Bitmap
import android.os.Build
import android.view.accessibility.AccessibilityEvent
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicBoolean

class AssistantAccessibilityService : AccessibilityService() {
  companion object {
    @Volatile private var instance: AssistantAccessibilityService? = null
    fun current(): AssistantAccessibilityService? = instance
  }

  private val captureInProgress = AtomicBoolean(false)
  @Volatile private var activePackageName: String? = null

  override fun onServiceConnected() {
    super.onServiceConnected()
    instance = this
  }

  override fun onAccessibilityEvent(event: AccessibilityEvent?) {
    // Keep only the foreground package identifier; never inspect event text or nodes.
    activePackageName = event?.packageName?.toString()
  }

  override fun onInterrupt() {
    // No continuous monitoring is performed.
  }

  override fun onDestroy() {
    if (instance === this) instance = null
    activePackageName = null
    super.onDestroy()
  }

  fun captureOnce(onResult: (Result<Capture>) -> Unit) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
      onResult(Result.failure(IllegalStateException("Screen capture requires Android 11 or newer.")))
      return
    }
    if (!captureInProgress.compareAndSet(false, true)) {
      onResult(Result.failure(IllegalStateException("A screen capture is already running.")))
      return
    }
    try {
      takeScreenshot(
        android.view.Display.DEFAULT_DISPLAY,
        Executor { it.run() },
        object : TakeScreenshotCallback {
          override fun onSuccess(screenshot: ScreenshotResult) {
            val hardwareBuffer = screenshot.hardwareBuffer
            try {
              val width = hardwareBuffer.width
              val height = hardwareBuffer.height
              val bitmap = Bitmap.wrapHardwareBuffer(
                hardwareBuffer,
                screenshot.colorSpace
              ) ?: throw IllegalStateException("Could not decode screenshot buffer.")
              val output = ByteArrayOutputStream()
              try {
                val softwareBitmap = bitmap.copy(Bitmap.Config.ARGB_8888, false)
                  ?: throw IllegalStateException("Could not convert screenshot to PNG.")
                try {
                  softwareBitmap.compress(Bitmap.CompressFormat.PNG, 100, output)
                } finally {
                  softwareBitmap.recycle()
                }
              } finally {
                bitmap.recycle()
              }
              val packageName = activePackageName
                ?: throw IllegalStateException("Android has not reported the active app yet.")
              onResult(Result.success(Capture(output.toByteArray(), width, height, packageName)))
            } catch (error: Throwable) {
              onResult(Result.failure(error))
            } finally {
              hardwareBuffer.close()
              captureInProgress.set(false)
            }
          }

          override fun onFailure(errorCode: Int) {
            captureInProgress.set(false)
            onResult(Result.failure(IllegalStateException("Android screenshot failed (code $errorCode).")))
          }
        }
      )
    } catch (error: Throwable) {
      captureInProgress.set(false)
      onResult(Result.failure(error))
    }
  }

  data class Capture(val png: ByteArray, val width: Int, val height: Int, val packageName: String)
}
