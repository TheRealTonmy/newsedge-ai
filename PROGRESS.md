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

### Phase 7 — Verification Results & Phase 8 Senior Financial Systems Audit
- **Senior Financial Systems Audit (P0–P2 Remediations)**:
  - **Security (P0-1)**: Enforced optional Bearer authentication (`_safe_eq` constant-time UTF-8 `hmac.compare_digest`) across all non-health REST routers and `/ws/v1/stream` (`1008` on invalid token), disabled `allow_credentials` on wildcard CORS, and locked `/api/v1/dev/replay` in production.
  - **Signal Quality (P0-2, P0-3, P0-4)**: Added 24-hour cross-article conflicting-news check (blocking `BUY` after recent same-ticker `BEARISH`/dilution/regulatory/going-concern signals); closed Gate 3 closed-market, missing-bars (`None`), flat-tape (`0.0%`), post-news sell-the-news, and `PARTIALLY_PRICED_IN` extended-run loopholes; cached `TickerExtractor` (300s TTL); auto-upserted verified SEC EDGAR tickers (`BTLN`, `NOK` live with zero fabricated prices); and downgraded 4+ ticker roundups to `role="mentioned"`.
  - **Latency, Deduplication & Atomic Quota (P1-1..P1-3)**: Parallelized news polling via `asyncio.gather`, capped Redis Streams (`MAXLEN ~ 5000`) with pre-enqueue `dedup:ext:` filtering, expanded pundit/opinion recap patterns and Tier-3 (`0.55`) source scoring, isolated cross-company and `[synthetic]` L2 story clusters, and upgraded `QuotaManager` to atomic Redis Lua reservation plus a 300s `auth_error` upstream cooldown.
  - **Transparency & WS Hardening (P2-1, P2-2)**: Documented both 6-Gate Composite and Bearish Severity formulas in `SCORING_METHODOLOGY_DOC`, removed LLM confidence-invention prompting, fixed tickerless WS filter leakage, and capped inbound WS frames at `4096` bytes.
- **Backend `pytest -v`**: **61/61 passed, 0 failed** (38 baseline + 13 audit + 6 post-audit + 4 final master phase tests in `tests/test_final_master_phase.py`).
- **iOS `tsc --noEmit`**: **0 errors**.
- **iOS `jest --watchAll=false`**: **6/6 suites, 12/12 tests passed** (`NewsCard`, `SignalCard`, `GateAuditPanel`, `LiquidGlassSurface`, `FreshnessBadge`, `useNewsEdgeStore`).
- **Expo iOS Production Bundle (`expo export --platform ios`)**: **2.8 MB Hermes bundle (`1,235 modules`)** + `expo config --type public` verified.
- **Live Server & WebSocket E2E (`uvicorn` on port `8000`)**: **Google Gemini `status: "active"`** (`gemini-3.5-flash-lite`, `rate_limit_status: "ok"`, `rpd_used: 8/500`, `tokens_used: 31,342`, `deferred_queue_depth` actively draining `145 → 120 → 95` with **24+ real Gemini-powered live signals** persisted in PostgreSQL); SEC EDGAR (`6,070` items), Company IR (`3,480`), Financial RSS (`5,758`), Finnhub (`656`); Yahoo Finance (`149 ok`), CNBC (`51 ok`), Massive (`24 ok`, delayed Free/Starter aggs), Finnhub Quote (`45 ok`); WebSocket `connection.ready` & `pong` verified.

### Phase 9 — Post-Audit Gemini-Only Hardening, Massive Fix, iOS 26 Polish & EAS Preparation
- **Gemini-Only Architecture**: Permanently disabled OpenAI selection (`build_ai_provider` locked to `GeminiAIProvider`), added `sanitize_api_token`, non-secret `diagnose_gemini_key_shape` (supports both 39-char `AIza...` and `AQ....` Google AI Studio keys), full `scrub_secrets` log/Redis redaction, `HttpRetryOptions(attempts=1)` with controlled transient `5xx`/network jittered retry, free-tier-only `404`/`503`-exhaustion model fallback (`gemini-3.5-flash-lite` → `gemini-3.6-flash` → `gemini-3.1-flash-lite` → `gemini-3.8-flash` → `gemini-4-hydrogen`), and 45s `upstream_unavailable` deferral to `queue:ai:deferred`.
- **Massive 401 Resolved**: Diagnosed duplicated whitespace-separated 32-char token paste (`len=65`) in `MASSIVE_API_KEY`; `clean_massive_api_key` resolves `401` → `200 OK`, memoizes Free/Starter `403` L1 snapshot unentitlement to use `/v2/aggs` (`data_freshness="delayed"`, `delay_minutes=15`, zero fabricated spreads), respects 5 RPM via 60s `429` cooldown, and `MarketDataRouter` prefers real-time feeds during open US sessions.

### Phase 10 — Live Gemini Activation, Phase 2 Discord Integration, Final Audit & iOS 26 Completion
- **Live Gemini Activated**: Stored user's 53-char `AQ....` key securely in gitignored `backend/.env` (`chmod 600`, loaded ahead of stale container env via `settings_customise_sources`, isolated in pytest via `NEWSEDGE_IGNORE_DOTENV=1`). Verified uncached real financial news catalyst extraction (`gemini-3.5-flash-lite`, `925` tokens, `EARNINGS_BEAT_RAISE`, `llm_confidence: 0.0`).
- **Final Financial Audit (Look-Ahead Bias & Slippage)**: Hardened `/api/v1/signals/performance` to reject post-dated entry snapshots (`>30s`), require both `captured_at` and `as_of_timestamp >= maturity_cutoff`, pick the earliest matured snapshot, and compute round-trip spread + slippage `net_return_pct` (`max(10, (avg_spread + 0.05)*100)` bps or `20`/`35` bps on free OHLCV feeds) with `look_ahead_guard_enforced: true`.
- **Phase 2 Discord Webhook Integration**: Added `DiscordDispatcher` (`app/services/notifications/discord_dispatcher.py`) with strict Discord URL SSRF validation, token masking, verdict/ticker/score/synthetic filters, cooldown deduplication, `429` `Retry-After` rate-limit protection, and Redis `queue:discord:retry` background draining wired into Stage 4 alongside push notifications. Added `GET/PUT /api/v1/notifications/discord/config`, `POST /api/v1/notifications/discord/test`, `GET /api/v1/notifications/preferences`, and `POST /api/v1/notifications/test`.
- **iOS 26.0+ Screen Completion**: Added Liquid Glass intelligence summary strip on Home (`index.tsx`), `ALL` / `LIVE WIRE` / `DELAYED RSS` chips on Breaking News (`news.tsx`), `All US Tickers` / `My Watchlist` toggle (`watchlist.tsx`), pull-to-refresh on Ticker Detail (`ticker/[symbol].tsx`), net-of-slippage / `NO LOOK-AHEAD` UI on Performance (`performance.tsx`), and device preference hydration + Test Push + Phase 2 Discord configuration card on Alerts (`alerts.tsx`).

## Remaining Credentials & External Steps
1. **Expo EAS Production `.ipa` Build & Physical-Device APNs Testing**: `ios-app/app.config.ts` and `ios-app/eas.json` are production-ready (`docs/EAS_IOS26_BUILD.md`), awaiting `EXPO_TOKEN`, Apple Developer Team ID (`appleTeamId`), Apple ID (`appleId`), App Store Connect numeric app ID (`ascAppId`), registered App ID `ai.newsedge.ios` with Push Notifications capability, and APNs `.p8` key. **No `.ipa` has been built yet.**
2. **Discord Channel Webhook URL (Optional — Phase 2)**: Ready to activate via the iOS **Alerts** tab or `PUT /api/v1/notifications/discord/config` (no webhook URL is hardcoded).
3. **Optional `BENZINGA_API_KEY`**: Not configured and not required.
