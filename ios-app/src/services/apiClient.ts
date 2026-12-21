import {
  BackendHealth,
  DiscordAlertConfig,
  MonitoringDashboard,
  NewsArticle,
  NotificationDelivery,
  NotificationPreferences,
  SignalPerformanceResponse,
  SignalType,
  TickerItem,
  TickerOverview,
  TradingSignal,
  WatchlistEntry,
} from '@/types/api';

let _apiAuthToken: string | null = null;

export function setApiClientAuthToken(token: string | null | undefined): void {
  const cleaned = (token || '').trim();
  _apiAuthToken = cleaned || null;
}

function buildUrl(baseUrl: string, path: string, query?: Record<string, string | number | boolean | undefined>) {
  const cleanBase = baseUrl.replace(/\/+$/, '');
  const url = new URL(`${cleanBase}${path}`);
  if (query) {
    Object.entries(query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        url.searchParams.set(k, String(v));
      }
    });
  }
  return url.toString();
}

const REQUEST_TIMEOUT_MS = 12_000;

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const authHeaders: Record<string, string> = _apiAuthToken
    ? { Authorization: `Bearer ${_apiAuthToken}` }
    : {};
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      ...init,
      signal: init?.signal ?? controller.signal,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...authHeaders,
        ...(init?.headers || {}),
      },
    });
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
    }
    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      throw new Error(`Request timed out after ${REQUEST_TIMEOUT_MS / 1000}s`);
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

export const apiClient = {
  getHealth(baseUrl: string): Promise<BackendHealth> {
    return requestJson<BackendHealth>(buildUrl(baseUrl, '/api/v1/health'));
  },

  getMonitoringDashboard(baseUrl: string): Promise<MonitoringDashboard> {
    return requestJson<MonitoringDashboard>(buildUrl(baseUrl, '/api/v1/monitoring/dashboard'));
  },

  getSignals(
    baseUrl: string,
    params: {
      signalType?: SignalType | 'ALL';
      symbol?: string;
      includeSynthetic: boolean;
      limit?: number;
    }
  ): Promise<{ items: TradingSignal[]; total: number; include_synthetic: boolean }> {
    return requestJson(
      buildUrl(baseUrl, '/api/v1/signals', {
        signal_type: params.signalType && params.signalType !== 'ALL' ? params.signalType : undefined,
        symbol: params.symbol,
        include_synthetic: params.includeSynthetic,
        limit: params.limit ?? 50,
      })
    );
  },

  getSignalPerformance(
    baseUrl: string,
    params: { includeSynthetic: boolean; minMaturityMinutes?: number }
  ): Promise<SignalPerformanceResponse> {
    return requestJson<SignalPerformanceResponse>(
      buildUrl(baseUrl, '/api/v1/signals/performance', {
        include_synthetic: params.includeSynthetic,
        min_maturity_minutes: params.minMaturityMinutes ?? 5,
      })
    );
  },

  getSignalById(baseUrl: string, id: string): Promise<TradingSignal> {
    return requestJson<TradingSignal>(buildUrl(baseUrl, `/api/v1/signals/${id}`));
  },

  getNews(
    baseUrl: string,
    params: { symbol?: string; includeSynthetic: boolean; limit?: number }
  ): Promise<{ items: NewsArticle[]; total: number; include_synthetic: boolean }> {
    return requestJson(
      buildUrl(baseUrl, '/api/v1/news', {
        symbol: params.symbol,
        include_synthetic: params.includeSynthetic,
        limit: params.limit ?? 50,
      })
    );
  },

  getTickers(
    baseUrl: string,
    params: { q?: string; includeSynthetic: boolean }
  ): Promise<TickerItem[]> {
    return requestJson<TickerItem[]>(
      buildUrl(baseUrl, '/api/v1/tickers', {
        q: params.q,
        include_synthetic: params.includeSynthetic,
        limit: 100,
      })
    );
  },

  getTickerOverview(
    baseUrl: string,
    symbol: string,
    includeSynthetic: boolean
  ): Promise<TickerOverview> {
    return requestJson<TickerOverview>(
      buildUrl(baseUrl, `/api/v1/tickers/${encodeURIComponent(symbol)}/overview`, {
        include_synthetic: includeSynthetic,
      })
    );
  },

  getWatchlist(baseUrl: string, deviceId: string): Promise<WatchlistEntry[]> {
    return requestJson<WatchlistEntry[]>(buildUrl(baseUrl, '/api/v1/watchlist'), {
      headers: { 'X-Device-ID': deviceId },
    });
  },

  addToWatchlist(baseUrl: string, deviceId: string, symbol: string): Promise<void> {
    return requestJson(buildUrl(baseUrl, `/api/v1/watchlist/${encodeURIComponent(symbol)}`), {
      method: 'POST',
      headers: { 'X-Device-ID': deviceId },
    });
  },

  removeFromWatchlist(baseUrl: string, deviceId: string, symbol: string): Promise<void> {
    return requestJson(buildUrl(baseUrl, `/api/v1/watchlist/${encodeURIComponent(symbol)}`), {
      method: 'DELETE',
      headers: { 'X-Device-ID': deviceId },
    });
  },

  registerDevice(
    baseUrl: string,
    body: {
      device_id: string;
      expo_push_token?: string | null;
      ios_version?: string | null;
    }
  ): Promise<NotificationPreferences> {
    return requestJson<NotificationPreferences>(buildUrl(baseUrl, '/api/v1/notifications/devices'), {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  updateNotificationPreferences(
    baseUrl: string,
    body: Partial<NotificationPreferences> & { device_id: string }
  ): Promise<NotificationPreferences> {
    return requestJson<NotificationPreferences>(
      buildUrl(baseUrl, '/api/v1/notifications/preferences'),
      {
        method: 'PATCH',
        body: JSON.stringify(body),
      }
    );
  },

  getNotificationPreferences(baseUrl: string, deviceId: string): Promise<NotificationPreferences> {
    return requestJson<NotificationPreferences>(
      buildUrl(baseUrl, '/api/v1/notifications/preferences'),
      {
        headers: { 'X-Device-ID': deviceId },
      }
    );
  },

  sendTestPush(
    baseUrl: string,
    deviceId: string
  ): Promise<{ status: string; provider_ticket_id?: string | null; detail?: string }> {
    return requestJson(buildUrl(baseUrl, '/api/v1/notifications/test'), {
      method: 'POST',
      headers: { 'X-Device-ID': deviceId },
    });
  },

  getDiscordConfig(baseUrl: string): Promise<DiscordAlertConfig> {
    return requestJson<DiscordAlertConfig>(
      buildUrl(baseUrl, '/api/v1/notifications/discord/config')
    );
  },

  updateDiscordConfig(
    baseUrl: string,
    body: {
      webhook_url?: string;
      clear_webhook?: boolean;
      enabled?: boolean;
      signal_types?: SignalType[];
      alert_tickers?: string[];
      min_signal_score?: number;
      include_synthetic?: boolean;
      cooldown_seconds?: number;
    }
  ): Promise<DiscordAlertConfig> {
    return requestJson<DiscordAlertConfig>(
      buildUrl(baseUrl, '/api/v1/notifications/discord/config'),
      {
        method: 'PUT',
        body: JSON.stringify(body),
      }
    );
  },

  sendTestDiscord(
    baseUrl: string
  ): Promise<{ status: string; http_status?: number; detail?: string; error?: string }> {
    return requestJson(buildUrl(baseUrl, '/api/v1/notifications/discord/test'), {
      method: 'POST',
    });
  },

  getNotificationHistory(baseUrl: string, deviceId: string): Promise<NotificationDelivery[]> {
    return requestJson<NotificationDelivery[]>(buildUrl(baseUrl, '/api/v1/notifications/history'), {
      headers: { 'X-Device-ID': deviceId },
    });
  },

  runSyntheticReplay(baseUrl: string): Promise<{
    status: string;
    is_synthetic: boolean;
    data_source_label: string;
    fixtures_enqueued: number;
    pipeline_summary: Record<string, number>;
  }> {
    return requestJson(buildUrl(baseUrl, '/api/v1/dev/replay'), {
      method: 'POST',
    });
  },
};
