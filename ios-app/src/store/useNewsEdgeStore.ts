import { create } from 'zustand';
import Constants from 'expo-constants';
import * as SecureStore from 'expo-secure-store';
import {
  BackendHealth,
  NewsArticle,
  SignalType,
  TradingSignal,
  WatchlistEntry,
} from '@/types/api';
import { setApiClientAuthToken } from '@/services/apiClient';
import { WsStatus } from '@/services/wsClient';

export type ThemeOverride = 'system' | 'light' | 'dark';

const SECURE_AUTH_TOKEN_KEY = 'newsedge_api_auth_token';
const SECURE_API_BASE_URL_KEY = 'newsedge_api_base_url';
const SECURE_THEME_OVERRIDE_KEY = 'newsedge_theme_override';
const SECURE_DEVICE_ID_KEY = 'newsedge_device_id';
const DEFAULT_API_URL =
  (Constants.expoConfig?.extra?.defaultApiUrl as string | undefined) || 'http://127.0.0.1:8000';

function generateDeviceId(): string {
  return `ios26-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

interface NewsEdgeState {
  apiBaseUrl: string;
  apiAuthToken: string;
  deviceId: string;
  themeOverride: ThemeOverride;
  includeSynthetic: boolean;
  signalFilter: SignalType | 'ALL';
  wsStatus: WsStatus;
  lastLatencyMs: number | null;
  signals: TradingSignal[];
  news: NewsArticle[];
  watchlist: WatchlistEntry[];
  health: BackendHealth | null;

  setApiBaseUrl: (url: string) => void;
  setApiAuthToken: (token: string) => void;
  hydrateAuthToken: () => Promise<void>;
  hydratePersistedState: () => Promise<void>;
  setThemeOverride: (mode: ThemeOverride) => void;
  setIncludeSynthetic: (value: boolean) => void;
  setSignalFilter: (filter: SignalType | 'ALL') => void;
  setWsStatus: (status: WsStatus) => void;
  setLastLatencyMs: (ms: number | null) => void;
  setSignals: (signals: TradingSignal[]) => void;
  upsertSignal: (signal: TradingSignal) => void;
  setNews: (items: NewsArticle[]) => void;
  upsertNews: (article: NewsArticle) => void;
  setWatchlist: (items: WatchlistEntry[]) => void;
  setHealth: (health: BackendHealth | null) => void;
}

export const useNewsEdgeStore = create<NewsEdgeState>((set, get) => ({
  apiBaseUrl: DEFAULT_API_URL,
  apiAuthToken: '',
  deviceId: 'ios26-newsedge-device-local',
  themeOverride: 'system',
  includeSynthetic: false,
  signalFilter: 'ALL',
  wsStatus: 'disconnected',
  lastLatencyMs: null,
  signals: [],
  news: [],
  watchlist: [],
  health: null,

  setApiBaseUrl: (apiBaseUrl) => {
    const cleaned = apiBaseUrl.trim().replace(/\/+$/, '');
    const nextUrl = cleaned || DEFAULT_API_URL;
    set({ apiBaseUrl: nextUrl });
    if (cleaned) {
      SecureStore.setItemAsync(SECURE_API_BASE_URL_KEY, nextUrl).catch(() => undefined);
    } else {
      SecureStore.deleteItemAsync(SECURE_API_BASE_URL_KEY).catch(() => undefined);
    }
  },
  setApiAuthToken: (token) => {
    const cleaned = token.trim();
    setApiClientAuthToken(cleaned);
    set({ apiAuthToken: cleaned });
    if (cleaned) {
      SecureStore.setItemAsync(SECURE_AUTH_TOKEN_KEY, cleaned).catch(() => undefined);
    } else {
      SecureStore.deleteItemAsync(SECURE_AUTH_TOKEN_KEY).catch(() => undefined);
    }
  },
  hydratePersistedState: async () => {
    try {
      const [savedToken, savedUrl, savedTheme, savedDeviceId] = await Promise.all([
        SecureStore.getItemAsync(SECURE_AUTH_TOKEN_KEY),
        SecureStore.getItemAsync(SECURE_API_BASE_URL_KEY),
        SecureStore.getItemAsync(SECURE_THEME_OVERRIDE_KEY),
        SecureStore.getItemAsync(SECURE_DEVICE_ID_KEY),
      ]);

      const patch: Partial<NewsEdgeState> = {};

      if (savedToken && savedToken.trim()) {
        const cleaned = savedToken.trim();
        setApiClientAuthToken(cleaned);
        patch.apiAuthToken = cleaned;
      }

      if (savedUrl && savedUrl.trim()) {
        patch.apiBaseUrl = savedUrl.trim().replace(/\/+$/, '');
      }

      if (savedTheme === 'system' || savedTheme === 'light' || savedTheme === 'dark') {
        patch.themeOverride = savedTheme;
      }

      if (savedDeviceId && savedDeviceId.trim()) {
        patch.deviceId = savedDeviceId.trim();
      } else {
        const generated = generateDeviceId();
        patch.deviceId = generated;
        SecureStore.setItemAsync(SECURE_DEVICE_ID_KEY, generated).catch(() => undefined);
      }

      if (Object.keys(patch).length > 0) {
        set(patch);
      }
    } catch {
      // Ignore secure storage unavailability on simulator/web
    }
  },
  hydrateAuthToken: async () => {
    await get().hydratePersistedState();
  },
  setThemeOverride: (themeOverride) => {
    set({ themeOverride });
    SecureStore.setItemAsync(SECURE_THEME_OVERRIDE_KEY, themeOverride).catch(() => undefined);
  },
  setIncludeSynthetic: (includeSynthetic) =>
    set((state) => ({
      includeSynthetic,
      // Rule 4: Immediately scrub synthetic items from memory when user disables synthetic mode
      signals: includeSynthetic ? state.signals : state.signals.filter((s) => !s.is_synthetic),
      news: includeSynthetic ? state.news : state.news.filter((n) => !n.is_synthetic),
    })),
  setSignalFilter: (signalFilter) => set({ signalFilter }),
  setWsStatus: (wsStatus) => set({ wsStatus }),
  setLastLatencyMs: (lastLatencyMs) => set({ lastLatencyMs }),
  setSignals: (signals) => set({ signals }),
  upsertSignal: (signal) => {
    const { includeSynthetic } = get();
    if (signal.is_synthetic && !includeSynthetic) return;
    set((state) => {
      const rest = state.signals.filter((s) => s.id !== signal.id);
      return { signals: [signal, ...rest].slice(0, 200) };
    });
  },
  setNews: (news) => set({ news }),
  upsertNews: (article) => {
    const { includeSynthetic } = get();
    if (article.is_synthetic && !includeSynthetic) return;
    set((state) => {
      const rest = state.news.filter((n) => n.id !== article.id);
      return { news: [article, ...rest].slice(0, 200) };
    });
  },
  setWatchlist: (watchlist) => set({ watchlist }),
  setHealth: (health) => set({ health }),
}));
