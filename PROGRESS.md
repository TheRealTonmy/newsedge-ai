# NEWSEDGE AI Architect — Engineering Progress Report

## Completed & Verified

### Phase 1 — Backend Core, PostgreSQL 16 & Redis 7 Streams
- FastAPI (`app/main.py`) with security headers, `Cache-Control: no-store`, Redis sliding-window rate limiting, and `X-Device-ID` / optional Bearer authentication.
- PostgreSQL 16.16 with Alembic migrations `0001_initial_newsedge_schema` → `0002_free_first_architecture` → `0003_signal_enrichment` (11 tables, strict CHECK/UNIQUE constraints, 64 factual US equity tickers seeded with zero invented prices).
- Redis 7.0.15 Streams (`stream:news:raw`, `stream:news:deduped`, `stream:news:enriched`, `stream:signals:generated`, `stream:dlq`) and Pub/Sub (`pubsub:realtime:events`) feeding WebSocket `/ws/v1/stream`.

### Phase 2 — Live Financial News Ingestion, Deduplication & Ticker Mapping
- Free authoritative sources verified live: **SEC EDGAR** (105 filings/poll), **Company IR Wires** (GlobeNewswire, Business Wire, PR Newswire, FDA — 60 announcements/poll), **Financial RSS** (MarketWatch, CNBC, Yahoo Ticker RSS — 99 articles/poll).
- Optional providers: **Finnhub** verified live (`FINNHUB_API_KEY` — 100 articles/poll); **Benzinga** cleanly optional (`BENZINGA_API_KEY` not required).
- L1 exact deduplication, L2 64-bit SimHash + Jaccard story clustering, L3 recap/age decay, ambiguous English-word ticker guard, and per-provider circuit breakers.

### Phase 3 — Market Data & Pre/Post-News Reaction Comparison
- Provider-independent `MarketDataRouter`: optional **Massive** → free **Yahoo Finance Chart v8** → free **CNBC Quote JSON** → optional **Finnhub Quote**, with Redis caching and strict `data_freshness` (`real_time` / `delayed` / `cached` / `synthetic` / `unavailable`).
- Deterministic pre-news vs. post-news 1-minute bar comparison (`pre_news_price`, `post_news_price_change_pct`, `pre_news_volume_5m`, `post_news_volume_5m`, `post_news_volume_ratio`), returning `None` honestly when intraday bars do not bracket the publication timestamp.
- Verified live automatic fallback from Massive `401 Unauthorized` → Yahoo Finance HTTP 200 (`NVDA = $141.22`, `RVOL = 1.143`).

### Phase 4 — Google Gemini Free-Tier AI Analysis & 6-Gate Signal Engine
- `GeminiAIProvider` (`google-genai` v3.12.0, default `gemini-3.5-flash-lite`, 15 RPM / 250K TPM / 500 RPD free) with structured JSON output extracting catalyst category, direction, materiality, sentiment, priced-in assessment, `bullish_arguments`, `bearish_arguments`, `invalidation_conditions`, and risk flags.
- `QuotaManager` enforcing RPM/TPM/RPD limits, midnight Pacific Time reset, Redis cluster/content caching, deterministic pre-filtering, batching, and `queue:ai:deferred` retry queue with **zero paid auto-fallback**.
- Deterministic 6-Gate Quantitative Signal Engine producing `BUY`, `WATCH`, `AVOID`, `BEARISH`, deterministic `risk_level` (`LOW`/`MODERATE`/`HIGH`/`EXTREME`), deterministic `time_horizon` (`INTRADAY`/`SWING_1_5D`/`MULTI_WEEK`/`EVENT_DRIVEN`), and documented scoring methodology (no invented confidence percentages).

### Phase 5 — iOS 26.0+ Application (`ios-app/`)
- Expo SDK 58 / React Native 0.88.2 / React 19.3 / TypeScript / Zustand, configured exclusively for `ios` with minimum deployment target `26.0`.
- Liquid Glass UI (`LiquidGlassSurface`) with `isLiquidGlassAvailable()`, `isGlassEffectAPIAvailable()`, and `Reduce Transparency` opaque fallback; Light & Dark mode; haptics; SF Symbols tabs.
- Screens: Live Signals & Opportunities (`index.tsx`), Breaking News (`news.tsx`), Stock Search & Watchlist (`watchlist.tsx`), Push Notification Settings (`alerts.tsx`), System & API Monitoring Dashboard (`settings.tsx`), Signal Audit Detail (`signal/[id].tsx`), Ticker Detail (`ticker/[symbol].tsx`), and Honest Historical Signal Performance (`performance.tsx`).

### Phase 6 — Push Notifications
- Expo/APNs `PushDispatcher` with per-device verdict filters, minimum score thresholds, per-ticker `alert_tickers` filters, watchlist-only mode, quiet hours, 15-minute per-ticker cooldown, `DeviceNotRegistered` cleanup, and strict synthetic opt-in isolation.

### Phase 7 — Verification Results
- **Backend `pytest -v`**: **38/38 passed, 0 failed, 0 warnings** (9.83s).
- **iOS `tsc --noEmit`**: **0 errors**.
- **iOS `jest --watchAll=false`**: **5/5 suites, 9/9 tests passed**.
- **Expo iOS Production Bundle (`expo export --platform ios`)**: **2.7 MB Hermes bundle (`1,233 modules`)**.
- **Live Server & WebSocket E2E (`uvicorn` on port `8000`)**: **361 live articles** persisted, `stream:dlq: 0`, all 14 real-time WebSocket frames (`7 news.created` + `7 signal.created` with full risk/horizon/bull/bear/invalidation payloads) verified live.

## Remaining Credentials & External Steps
1. **Valid `GEMINI_API_KEY` (Required for live AI calls)**: The environment key currently present was rejected by Google AI Studio with `400 INVALID_ARGUMENT (API_KEY_INVALID)`. Providing a valid Google AI Studio key will immediately activate live Gemini structured extraction (and `/api/v1/monitoring/dashboard` now flags `status: "invalid_api_key"` honestly until updated).
2. **Optional `MASSIVE_API_KEY` (Optional)**: The environment key currently present returned `401 Unauthorized` on `api.massive.com`; the router cleanly falls back to free Yahoo Finance & CNBC feeds, and Gate 5 automatically enforces its stricter `$5+` / `$20M+` 20d dollar-volume tier.
3. **Optional `BENZINGA_API_KEY` (Optional)**: Not configured and not required.
4. **Native iOS 26 Simulator / Device Runtime Verification**: Requires macOS Xcode 26 or Expo EAS Build (`EXPO_TOKEN` + Apple Developer credentials) to compile `.ipa` and verify iOS 26 runtime rendering and physical-device APNs delivery.
5. **Phase 2 Discord Signal Bot**: Optional Redis Streams consumer (`cg:discord`) for live advisory embeds.
