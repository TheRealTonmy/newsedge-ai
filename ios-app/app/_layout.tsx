import React, { useEffect, useRef } from 'react';
import { Stack, useRouter } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import * as Haptics from 'expo-haptics';
import * as Notifications from 'expo-notifications';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { NewsEdgeWsClient } from '@/services/wsClient';

export default function RootLayout() {
  const palette = useAppTheme();
  const router = useRouter();

  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const apiAuthToken = useNewsEdgeStore((s) => s.apiAuthToken);
  const hydratePersistedState = useNewsEdgeStore((s) => s.hydratePersistedState);
  const deviceId = useNewsEdgeStore((s) => s.deviceId);
  const includeSynthetic = useNewsEdgeStore((s) => s.includeSynthetic);
  const setHealth = useNewsEdgeStore((s) => s.setHealth);
  const setSignals = useNewsEdgeStore((s) => s.setSignals);
  const setNews = useNewsEdgeStore((s) => s.setNews);
  const setWatchlist = useNewsEdgeStore((s) => s.setWatchlist);
  const upsertSignal = useNewsEdgeStore((s) => s.upsertSignal);
  const upsertNews = useNewsEdgeStore((s) => s.upsertNews);
  const setWsStatus = useNewsEdgeStore((s) => s.setWsStatus);
  const setLastLatencyMs = useNewsEdgeStore((s) => s.setLastLatencyMs);

  const wsRef = useRef<NewsEdgeWsClient | null>(null);

  useEffect(() => {
    hydratePersistedState();
  }, [hydratePersistedState]);

  useEffect(() => {
    let active = true;
    const bootstrap = async () => {
      try {
        const [healthRes, sigRes, newsRes, wlRes] = await Promise.allSettled([
          apiClient.getHealth(apiBaseUrl),
          apiClient.getSignals(apiBaseUrl, { includeSynthetic }),
          apiClient.getNews(apiBaseUrl, { includeSynthetic }),
          apiClient.getWatchlist(apiBaseUrl, deviceId),
        ]);
        if (!active) return;
        if (healthRes.status === 'fulfilled') setHealth(healthRes.value);
        if (sigRes.status === 'fulfilled') setSignals(sigRes.value.items);
        if (newsRes.status === 'fulfilled') setNews(newsRes.value.items);
        if (wlRes.status === 'fulfilled') setWatchlist(wlRes.value);
      } catch {
        // Offline / unreachable handled by UI status pills
      }
    };
    bootstrap();

    const wsClient = new NewsEdgeWsClient(
      apiBaseUrl,
      () => ({
        include_synthetic: useNewsEdgeStore.getState().includeSynthetic,
        tickers: [],
        signal_types: [],
      }),
      {
        onStatus: (status) => setWsStatus(status),
        onLatency: (ms) => setLastLatencyMs(ms),
        onSignal: (signal) => {
          upsertSignal(signal);
          if (signal.signal_type === 'BUY' || signal.signal_type === 'BEARISH') {
            Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
          }
        },
        onNews: (article) => upsertNews(article),
      },
      () => useNewsEdgeStore.getState().apiAuthToken
    );
    wsRef.current = wsClient;
    wsClient.connect();

    return () => {
      active = false;
      wsClient.disconnect();
      wsRef.current = null;
    };
  }, [apiAuthToken, apiBaseUrl, deviceId, includeSynthetic, setHealth, setLastLatencyMs, setNews, setSignals, setWatchlist, setWsStatus, upsertNews, upsertSignal]);

  useEffect(() => {
    let active = true;
    Notifications.getLastNotificationResponseAsync()
      .then((response) => {
        if (!active || !response) return;
        const data = response.notification.request.content.data as { signalId?: string } | undefined;
        if (data?.signalId) {
          router.push(`/signal/${data.signalId}`);
        }
      })
      .catch(() => undefined);

    const sub = Notifications.addNotificationResponseReceivedListener((response) => {
      const data = response.notification.request.content.data as { signalId?: string } | undefined;
      if (data?.signalId) {
        router.push(`/signal/${data.signalId}`);
      }
    });
    return () => {
      active = false;
      sub.remove();
    };
  }, [router]);

  return (
    <SafeAreaProvider>
      <StatusBar style={palette.mode === 'dark' ? 'light' : 'dark'} />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: palette.background },
          headerTintColor: palette.textPrimary,
          headerShadowVisible: false,
          contentStyle: { backgroundColor: palette.background },
        }}
      >
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen
          name="signal/[id]"
          options={{ title: 'Signal Audit', headerBackTitle: 'Signals' }}
        />
        <Stack.Screen
          name="ticker/[symbol]"
          options={{ title: 'Ticker Intelligence', headerBackTitle: 'Back' }}
        />
        <Stack.Screen
          name="performance"
          options={{ title: 'Signal Performance', headerBackTitle: 'Signals' }}
        />
      </Stack>
    </SafeAreaProvider>
  );
}
