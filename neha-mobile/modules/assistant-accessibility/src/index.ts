import { requireOptionalNativeModule } from 'expo-modules-core';

export type AccessibilityStatus = {
  supported: boolean;
  enabled: boolean;
  connected: boolean;
};

export type CapturedScreen = {
  base64: string;
  mimeType: 'image/png';
  width: number;
  height: number;
  packageName: string;
  capturedAt: string;
};

export type GestureResult = {
  completed: boolean;
  verified: false;
};

type NativeAccessibilityModule = {
  getStatus(): Promise<AccessibilityStatus>;
  openAccessibilitySettings(): Promise<void>;
  captureScreen(): Promise<CapturedScreen>;
  tap(x: number, y: number): Promise<GestureResult>;
  swipe(startX: number, startY: number, endX: number, endY: number, durationMs: number): Promise<GestureResult>;
  goBack(): Promise<GestureResult>;
};

const nativeModule = requireOptionalNativeModule<NativeAccessibilityModule>(
  'AssistantAccessibility'
);

export function isAccessibilityModuleAvailable(): boolean {
  return nativeModule !== null;
}

export async function getAccessibilityStatus(): Promise<AccessibilityStatus> {
  if (!nativeModule) return { supported: false, enabled: false, connected: false };
  return nativeModule.getStatus();
}

export async function openAccessibilitySettings(): Promise<void> {
  if (!nativeModule) throw new Error('Accessibility control requires an Android development build.');
  return nativeModule.openAccessibilitySettings();
}

export async function captureScreen(): Promise<CapturedScreen> {
  if (!nativeModule) throw new Error('Accessibility control requires an Android development build.');
  return nativeModule.captureScreen();
}

export async function tapScreen(x: number, y: number): Promise<GestureResult> {
  if (!nativeModule) throw new Error('Screen gestures require an Android development build.');
  return nativeModule.tap(x, y);
}

export async function swipeScreen(
  startX: number, startY: number, endX: number, endY: number, durationMs = 350,
): Promise<GestureResult> {
  if (!nativeModule) throw new Error('Screen gestures require an Android development build.');
  return nativeModule.swipe(startX, startY, endX, endY, durationMs);
}

export async function goBackOnDevice(): Promise<GestureResult> {
  if (!nativeModule) throw new Error('Screen gestures require an Android development build.');
  return nativeModule.goBack();
}
