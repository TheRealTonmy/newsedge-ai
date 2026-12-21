import { create } from 'zustand';
import {
  BackendHealth,
  NewsArticle,
  SignalType,
  TradingSignal,
  WatchlistEntry,
} from '@/types/api';
import { WsStatus } from '@/services/wsClient';

export type ThemeOverride = 'system' | 'light' | 'dark';

interface NewsEdgeState {
  apiBaseUrl: string;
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
  apiBaseUrl: 'http://127.0.0.1:8000',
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

  setApiBaseUrl: (apiBaseUrl) => set({ apiBaseUrl }),
  setThemeOverride: (themeOverride) => set({ themeOverride }),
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
