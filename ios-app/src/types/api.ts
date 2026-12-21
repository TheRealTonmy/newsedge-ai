export type SignalType = 'BUY' | 'WATCH' | 'AVOID' | 'BEARISH';
export type ConfidenceTier = 'HIGH' | 'MEDIUM' | 'LOW';
export type RiskLevel = 'LOW' | 'MODERATE' | 'HIGH' | 'EXTREME';
export type TimeHorizon = 'INTRADAY' | 'SWING_1_5D' | 'MULTI_WEEK' | 'EVENT_DRIVEN';

export interface GateCheckResult {
  gate: string;
  label: string;
  passed: boolean;
  score: number;
  weight: number;
  detail: string;
}

export interface TradingSignal {
  id: string;
  article_id: string;
  catalyst_id: string;
  market_snapshot_id: string | null;
  symbol: string;
  company_name: string | null;
  headline: string;
  source_name: string;
  source_url: string | null;
  ai_provider_model?: string | null;
  signal_type: SignalType;
  composite_score: number;
  confidence_tier: ConfidenceTier;
  risk_level?: RiskLevel;
  time_horizon?: TimeHorizon;
  catalyst_type: string;
  catalyst_direction: string;
  priced_in_assessment?: string;
  materiality_score: number;
  sentiment_score?: number;
  is_breaking_news?: boolean;
  urgency_tier?: string;
  stock_impact_score?: number;
  is_official_announcement?: boolean;
  is_market_moving?: boolean;
  credibility_score: number;
  novelty_score: number;
  reaction_score: number;
  volume_score: number;
  liquidity_score: number;
  risk_safety_score: number;
  gate_passed_all: boolean;
  gate_audit: Record<string, GateCheckResult>;
  primary_reason: string;
  reasoning_summary: string;
  key_facts: string[];
  risk_factors: string[];
  bullish_arguments?: string[];
  bearish_arguments?: string[];
  invalidation_conditions?: string[];
  scoring_methodology?: string;
  has_dilution_risk: boolean;
  has_regulatory_risk: boolean;
  has_going_concern_risk: boolean;
  last_price: number | null;
  day_change_pct: number | null;
  price_move_5m_pct: number | null;
  price_move_30m_pct: number | null;
  pre_news_price?: number | null;
  post_news_price_change_pct?: number | null;
  pre_news_volume_5m?: number | null;
  post_news_volume_5m?: number | null;
  post_news_volume_ratio?: number | null;
  rvol: number | null;
  bid_ask_spread_pct: number | null;
  avg_daily_dollar_volume_20d: number | null;
  market_session: string | null;
  market_data_provider?: string | null;
  data_freshness?: string | null;
  delay_minutes?: number;
  served_from_cache?: boolean;
  cache_age_seconds?: number;
  advisory_only: boolean;
  is_synthetic: boolean;
  data_source_label: string | null;
  created_at: string;
}

export interface TickerLink {
  symbol: string;
  role: 'primary' | 'mentioned';
  confidence: number;
  extraction_method: string;
}

export interface NewsArticle {
  id: string;
  provider: string;
  external_id: string;
  url: string | null;
  headline: string;
  teaser: string | null;
  author: string | null;
  source_name: string;
  source_credibility_tier: number;
  source_credibility_score: number;
  published_at: string;
  ingested_at: string;
  news_freshness?: 'live' | 'delayed' | 'synthetic';
  ingestion_lag_seconds?: number;
  story_cluster_id: string | null;
  cluster_article_count: number;
  novelty_score: number;
  is_recap: boolean;
  is_synthetic: boolean;
  data_source_label: string | null;
  tickers: TickerLink[];
}

export interface TickerItem {
  symbol: string;
  company_name: string;
  exchange: string;
  sector: string | null;
  market_cap: number | null;
  requires_qualifier: boolean;
  is_active: boolean;
  signal_count: number;
}

export interface WatchlistEntry {
  symbol: string;
  company_name: string;
  exchange: string;
  sector: string | null;
  added_at: string;
}

export interface TickerOverview {
  ticker: TickerItem;
  latest_snapshot: {
    symbol: string;
    provider: string;
    captured_at: string;
    market_session: string;
    last_price: number | null;
    prev_close: number | null;
    vwap: number | null;
    atr_14: number | null;
    bid_ask_spread_pct: number | null;
    rvol: number | null;
    day_change_pct: number | null;
    avg_daily_dollar_volume_20d: number | null;
    data_freshness?: string;
    delay_minutes?: number;
    as_of_timestamp?: string | null;
    served_from_cache?: boolean;
    cache_age_seconds?: number;
    is_synthetic: boolean;
    data_source_label: string | null;
  } | null;
  signals: TradingSignal[];
  news: NewsArticle[];
  include_synthetic: boolean;
}

export interface BackendHealth {
  status: 'ok' | 'degraded';
  service: string;
  architecture_mode?: string;
  active_ai_provider?: string;
  gemini_only_enforced?: boolean;
  gemini_model?: string;
  environment: string;
  advisory_only: boolean;
  ios_min_version: string;
  postgres: string;
  redis: string;
  stream_depths: Record<string, number>;
  providers: {
    gemini_configured?: boolean;
    free_news_active?: boolean;
    free_market_data_active?: boolean;
    benzinga_configured: boolean;
    finnhub_configured: boolean;
    massive_configured: boolean;
    openai_configured: boolean;
  };
  allow_synthetic_replay: boolean;
  discord_phase2_configured: boolean;
}

export interface ProviderMonitorEntry {
  provider_id: string;
  label: string;
  is_free: boolean;
  is_optional: boolean;
  configured: boolean;
  status: string;
  freshness_mode: string;
  requests_ok: number;
  requests_err: number;
  items_fetched?: number;
  cache_hits?: number;
  rate_limit_status: string;
  last_success_at: string | null;
  last_error: string | null;
}

export interface MonitoringDashboard {
  architecture_mode: string;
  zero_unexpected_spend: boolean;
  ai_provider: {
    provider_id: string;
    model: string;
    is_free_tier: boolean;
    gemini_only_enforced?: boolean;
    configured: boolean;
    status: string;
    deferred_queue_depth: number;
    auto_paid_fallback?: boolean;
    key_diagnostic?: {
      configured: boolean;
      matches_aiza_format: boolean;
      length: number;
      hint: string;
    };
    requests_ok: number;
    requests_429: number;
    requests_err: number;
    tokens_used: number;
    cache_hits: number;
    batched_items: number;
    deterministic_bypasses: number;
    rpm_used: number;
    rpm_limit: number | null;
    rpm_remaining: number | null;
    tpm_used: number;
    tpm_limit: number | null;
    rpd_used: number;
    rpd_limit: number | null;
    rpd_remaining: number | null;
    quota_resets_at: string;
    rate_limit_status: string;
    cooldown_until: string | null;
    last_success_at: string | null;
    last_error: string | null;
  };
  news_providers: ProviderMonitorEntry[];
  market_providers: ProviderMonitorEntry[];
  limitations: string[];
  feature_availability: Record<string, boolean>;
}

export interface NotificationPreferences {
  device_id: string;
  expo_push_token: string | null;
  ios_version: string | null;
  min_signal_score: number;
  signal_types: SignalType[];
  alert_tickers?: string[];
  watchlist_only: boolean;
  quiet_hours_start: number | null;
  quiet_hours_end: number | null;
  include_synthetic: boolean;
  is_active: boolean;
  updated_at: string;
}

export interface NotificationDelivery {
  id: string;
  signal_id: string;
  device_id: string;
  status: string;
  provider_ticket_id: string | null;
  error_message: string | null;
  sent_at: string;
}

export interface DiscordDeliveryItem {
  id: string;
  signal_id: string | null;
  symbol: string;
  signal_type: string;
  status: string;
  error: string | null;
  sent_at: string;
}

export interface DiscordAlertConfig {
  configured: boolean;
  webhook_masked: string | null;
  enabled: boolean;
  signal_types: SignalType[];
  alert_tickers: string[];
  min_signal_score: number;
  include_synthetic: boolean;
  cooldown_seconds: number;
  retry_queue_depth: number;
  recent_deliveries: DiscordDeliveryItem[];
}

export interface VerdictPerformanceStats {
  signal_type: SignalType;
  total_count: number;
  evaluated_count: number;
  directional_hit_rate_pct: number | null;
  avg_return_pct: number | null;
  median_return_pct: number | null;
  avg_net_return_pct?: number | null;
  net_hit_rate_pct?: number | null;
  assumed_round_trip_cost_bps?: number;
}

export interface SignalOutcomeRow {
  signal_id: string;
  symbol: string;
  signal_type: SignalType;
  composite_score: number;
  risk_level: RiskLevel;
  time_horizon: TimeHorizon;
  entry_price: number | null;
  latest_price: number | null;
  return_pct: number | null;
  directional_correct: boolean | null;
  estimated_cost_bps?: number | null;
  net_return_pct?: number | null;
  net_directional_correct?: boolean | null;
  elapsed_minutes: number | null;
  status: 'evaluated' | 'awaiting_post_snapshot' | 'no_entry_price';
  latest_data_freshness: string | null;
  is_synthetic: boolean;
  data_source_label: string | null;
  created_at: string;
}

export interface SignalPerformanceResponse {
  include_synthetic: boolean;
  total_signals: number;
  evaluated_signals: number;
  min_maturity_minutes: number;
  by_verdict: VerdictPerformanceStats[];
  recent_outcomes: SignalOutcomeRow[];
  methodology_note: string;
  look_ahead_guard_enforced?: boolean;
  slippage_model_note?: string;
  advisory_only: boolean;
}
