import { NewsArticle, TradingSignal } from '@/types/api';

export type WsStatus = 'connecting' | 'connected' | 'disconnected';

interface WsEnvelope {
  event: string;
  seq?: number;
  ts?: string;
  data?: unknown;
}

export class NewsEdgeWsClient {
  private ws: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private manuallyClosed = false;
  private backoffMs = 1000;

  constructor(
    private baseUrl: string,
    private getSubscription: () => {
      include_synthetic: boolean;
      tickers: string[];
      signal_types: string[];
    },
    private callbacks: {
      onStatus: (status: WsStatus) => void;
      onSignal: (signal: TradingSignal) => void;
      onNews: (article: NewsArticle) => void;
      onLatency?: (ms: number) => void;
    },
    private getAuthToken?: () => string
  ) {}

  connect(): void {
    this.manuallyClosed = false;
    this.openSocket();
  }

  updateSubscription(): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      const sub = this.getSubscription();
      this.ws.send(JSON.stringify({ action: 'subscribe', ...sub }));
    }
  }

  disconnect(): void {
    this.manuallyClosed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    this.callbacks.onStatus('disconnected');
  }

  private toWsUrl(httpUrl: string): string {
    const clean = httpUrl.replace(/\/+$/, '');
    const wsBase = clean.replace(/^https:\/\//i, 'wss://').replace(/^http:\/\//i, 'ws://');
    const token = (this.getAuthToken?.() || '').trim();
    if (token) {
      return `${wsBase}/ws/v1/stream?token=${encodeURIComponent(token)}`;
    }
    return `${wsBase}/ws/v1/stream`;
  }

  private openSocket(): void {
    if (this.manuallyClosed) return;
    this.callbacks.onStatus('connecting');
    try {
      this.ws = new WebSocket(this.toWsUrl(this.baseUrl));
    } catch {
      this.scheduleReconnect();
      return;
    }

    this.ws.onopen = () => {
      this.backoffMs = 1000;
      this.callbacks.onStatus('connected');
      this.updateSubscription();
    };

    this.ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as WsEnvelope;
        if (msg.ts && this.callbacks.onLatency) {
          const delta = Math.max(0, Date.now() - new Date(msg.ts).getTime());
          this.callbacks.onLatency(delta);
        }
        if (msg.event === 'signal.created' && msg.data) {
          this.callbacks.onSignal(msg.data as TradingSignal);
        } else if (msg.event === 'news.created' && msg.data) {
          this.callbacks.onNews(msg.data as NewsArticle);
        }
      } catch {
        // Ignore malformed frames
      }
    };

    this.ws.onerror = () => {
      this.callbacks.onStatus('disconnected');
    };

    this.ws.onclose = () => {
      this.callbacks.onStatus('disconnected');
      if (!this.manuallyClosed) {
        this.scheduleReconnect();
      }
    };
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer || this.manuallyClosed) return;
    const wait = this.backoffMs;
    this.backoffMs = Math.min(this.backoffMs * 2, 30_000);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.openSocket();
    }, wait);
  }
}
