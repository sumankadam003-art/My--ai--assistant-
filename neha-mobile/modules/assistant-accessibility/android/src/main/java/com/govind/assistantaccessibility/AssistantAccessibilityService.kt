package com.govind.assistantaccessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.os.Build
import android.view.Display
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
    // Only retain the foreground package identifier. Never inspect event text,
    // window content, accessibility nodes, or contact information.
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

  private fun validPoint(x: Float, y: Float): Boolean {
    val metrics = resources.displayMetrics
    return x.isFinite() && y.isFinite() && x >= 0f && y >= 0f &&
      x < metrics.widthPixels && y < metrics.heightPixels
  }

  fun tapOnce(x: Float, y: Float, onResult: (Result<Unit>) -> Unit) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
      onResult(Result.failure(IllegalStateException("Screen gestures require Android 7 or newer.")))
      return
    }
    if (!validPoint(x, y)) {
      onResult(Result.failure(IllegalArgumentException("Tap coordinates are outside the screen.")))
      return
    }
    val path = Path().apply { moveTo(x, y) }
    dispatch(path, 80L, onResult)
  }

  fun swipeOnce(
    startX: Float, startY: Float, endX: Float, endY: Float,
    durationMs: Long, onResult: (Result<Unit>) -> Unit
  ) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
      onResult(Result.failure(IllegalStateException("Screen gestures require Android 7 or newer.")))
      return
    }
    if (!validPoint(startX, startY) || !validPoint(endX, endY)) {
      onResult(Result.failure(IllegalArgumentException("Swipe coordinates are outside the screen.")))
      return
    }
    if (durationMs !in 100L..1500L) {
      onResult(Result.failure(IllegalArgumentException("Swipe duration must be between 100 and 1500 ms.")))
      return
    }
    val path = Path().apply {
      moveTo(startX, startY)
      lineTo(endX, endY)
    }
    dispatch(path, durationMs, onResult)
  }

  private fun dispatch(path: Path, durationMs: Long, onResult: (Result<Unit>) -> Unit) {
    val gesture = GestureDescription.Builder()
      .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs))
      .build()
    val accepted = dispatchGesture(gesture, object : GestureResultCallback() {
      override fun onCompleted(gestureDescription: GestureDescription?) {
        onResult(Result.success(Unit))
      }
      override fun onCancelled(gestureDescription: GestureDescription?) {
        onResult(Result.failure(IllegalStateException("Android cancelled the screen gesture.")))
      }
    }, null)
    if (!accepted) onResult(Result.failure(IllegalStateException("Android did not accept the screen gesture.")))
  }

  fun goBackOnce(): Boolean = performGlobalAction(GLOBAL_ACTION_BACK)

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
        Display.DEFAULT_DISPLAY,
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
