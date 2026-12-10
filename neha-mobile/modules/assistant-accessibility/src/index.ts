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

type NativeAccessibilityModule = {
  getStatus(): Promise<AccessibilityStatus>;
  openAccessibilitySettings(): Promise<void>;
  startBackend(): Promise<{ submitted: boolean; service: string }>;
  captureScreen(): Promise<CapturedScreen>;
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

export async function startBackend(): Promise<{ submitted: boolean; service: string }> {
  if (!nativeModule) throw new Error('Automatic backend startup requires an Android development build.');
  return nativeModule.startBackend();
}

export async function captureScreen(): Promise<CapturedScreen> {
  if (!nativeModule) throw new Error('Accessibility control requires an Android development build.');
  return nativeModule.captureScreen();
}
