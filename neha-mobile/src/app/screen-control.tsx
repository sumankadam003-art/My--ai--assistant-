import { useCallback, useEffect, useState } from 'react';
import { Image, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import {
  captureScreen,
  getAccessibilityStatus,
  isAccessibilityModuleAvailable,
  openAccessibilitySettings,
  type AccessibilityStatus,
  type CapturedScreen,
} from '../../modules/assistant-accessibility/src';

export default function ScreenControlScreen() {
  const [status, setStatus] = useState<AccessibilityStatus>({
    supported: false, enabled: false, connected: false,
  });
  const [preview, setPreview] = useState<CapturedScreen | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('Screen capture has not been requested.');

  const refresh = useCallback(async () => {
    try {
      setStatus(await getAccessibilityStatus());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not read accessibility status.');
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const requestCapture = async () => {
    setBusy(true);
    setMessage('Waiting for Android screenshot…');
    try {
      const result = await captureScreen();
      setPreview(result);
      setMessage('Captured on this device. The image remains in this screen until you clear it.');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Screen capture failed.');
    } finally {
      setBusy(false);
      await refresh();
    }
  };

  const available = Platform.OS === 'android' && isAccessibilityModuleAvailable();

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>Screen control</Text>
      <Text style={styles.description}>
        This is the first safe Android bridge. It can report accessibility status and capture a screenshot only after you press the button. It cannot tap, swipe, type, or make decisions yet.
      </Text>
      <View style={styles.panel}>
        <Text style={styles.label}>Platform</Text>
        <Text style={styles.value}>{Platform.OS}</Text>
        <Text style={styles.label}>Native module</Text>
        <Text style={styles.value}>{available ? 'Available' : 'Unavailable — use an Android development build'}</Text>
        <Text style={styles.label}>Accessibility permission</Text>
        <Text style={styles.value}>{status.enabled ? 'Enabled' : 'Not enabled'}</Text>
        <Text style={styles.label}>Service connection</Text>
        <Text style={styles.value}>{status.connected ? 'Connected' : 'Disconnected'}</Text>
      </View>
      <Pressable style={styles.button} onPress={() => void refresh()}>
        <Text style={styles.buttonText}>Refresh status</Text>
      </Pressable>
      <Pressable style={[styles.button, !available && styles.disabled]} disabled={!available} onPress={() => void openAccessibilitySettings()}>
        <Text style={styles.buttonText}>Open Android accessibility settings</Text>
      </Pressable>
      <Pressable style={[styles.button, (!available || !status.connected || busy) && styles.disabled]} disabled={!available || !status.connected || busy} onPress={() => void requestCapture()}>
        <Text style={styles.buttonText}>{busy ? 'Capturing…' : 'Capture screen now'}</Text>
      </Pressable>
      <Text accessibilityLiveRegion="polite" style={styles.message}>{message}</Text>
      {preview ? (
        <View style={styles.previewPanel}>
          <Text style={styles.label}>Local preview · {preview.width} × {preview.height}</Text>
          <Image source={{ uri: `data:image/png;base64,${preview.base64}` }} style={styles.preview} resizeMode="contain" />
          <Pressable style={styles.clearButton} onPress={() => setPreview(null)}>
            <Text style={styles.buttonText}>Clear screenshot from this screen</Text>
          </Pressable>
        </View>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 14 },
  title: { fontSize: 28, fontWeight: '700', color: '#172033' },
  description: { fontSize: 15, lineHeight: 22, color: '#4b5563' },
  panel: { backgroundColor: '#f1f5f9', borderRadius: 14, padding: 16, gap: 6 },
  label: { fontSize: 12, fontWeight: '700', color: '#64748b', textTransform: 'uppercase' },
  value: { fontSize: 15, color: '#172033', marginBottom: 8 },
  button: { backgroundColor: '#1d4ed8', borderRadius: 12, padding: 15, alignItems: 'center' },
  disabled: { opacity: 0.45 },
  buttonText: { color: '#fff', fontWeight: '600' },
  message: { color: '#334155', lineHeight: 21 },
  previewPanel: { gap: 10 },
  preview: { width: '100%', height: 360, backgroundColor: '#e2e8f0', borderRadius: 12 },
  clearButton: { backgroundColor: '#475569', borderRadius: 12, padding: 14, alignItems: 'center' },
});
