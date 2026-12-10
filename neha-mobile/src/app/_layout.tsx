import { useEffect } from 'react';
import { DarkTheme, DefaultTheme, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { useColorScheme } from 'react-native';

import { AnimatedSplashOverlay } from '@/components/animated-icon';
import { Stack } from 'expo-router';
import API_URL, { API_CONFIG_ERROR } from '../apiConfig';
import { startBackend } from '../../modules/assistant-accessibility/src';

SplashScreen.preventAutoHideAsync();

export default function TabLayout() {
  const colorScheme = useColorScheme();

  useEffect(() => {
    let cancelled = false;

    const isBackendReady = async (): Promise<boolean> => {
      try {
        const response = await fetch(`${API_URL}/health`);
        if (!response.ok) return false;
        const data: { ready?: boolean } = await response.json();
        return data.ready === true;
      } catch {
        return false;
      }
    };

    const bootstrapBackend = async () => {
      if (API_CONFIG_ERROR || await isBackendReady()) return;

      try {
        await startBackend();
      } catch {
        // Expo Go or a missing Termux permission cannot start the native service.
        // The home screen's existing health monitor reports the connection failure.
        return;
      }

      for (let attempt = 0; attempt < 30 && !cancelled; attempt += 1) {
        if (await isBackendReady()) return;
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
    };

    void bootstrapBackend();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <ThemeProvider value={colorScheme === 'dark' ? DarkTheme : DefaultTheme}>
      <AnimatedSplashOverlay />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: '#05080D' } }} />
    </ThemeProvider>
  );
}
