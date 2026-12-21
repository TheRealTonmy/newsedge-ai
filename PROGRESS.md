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
- **Backend `pytest -q`**: **57/57 passed, 0 failed** (38 baseline + 13 audit tests in `tests/test_audit_fixes.py` + 6 post-audit test suites in `tests/test_post_audit_phase.py`).
- **iOS `tsc --noEmit`**: **0 errors**.
- **iOS `jest --watchAll=false`**: **6/6 suites, 12/12 tests passed** (including `NewsCard.test.tsx`).
- **Expo iOS Production Bundle (`expo export --platform ios`)**: **2.7 MB Hermes bundle (`1,235 modules`)** + `expo config --type public` verified.
- **Live Server & WebSocket E2E (`uvicorn` on port `8000`)**: **519+ live articles** persisted with deterministic `news_freshness` (`live` vs `delayed`), **66+ tickers** (including live SEC auto-upserts), `stream:news:raw` bounded at `~5000`, `0` new DLQ failures under `auth_error` cooldown, and **live Massive API resolved (`HTTP 200`, `NVDA = $141.77`, `ATR-14 = $7.80`, `20d $vol = $46.9B`, honestly labeled `delayed` / `15m` on Free/Starter plan)**.

### Phase 9 — Post-Audit Gemini-Only Hardening, Massive Fix, iOS 26 Polish & EAS Preparation
- **Gemini-Only Architecture**: Permanently disabled OpenAI selection (`build_ai_provider` locked to `GeminiAIProvider`), added `sanitize_api_token`, non-secret `diagnose_gemini_key_shape`, full `scrub_secrets` log/Redis redaction, transient `5xx`/network jittered retry, and free-tier-only `404` model fallback (`gemini-3.5-flash-lite` → `gemini-3.6-flash` → `gemini-3.8-flash` → `gemini-4-hydrogen` → `gemini-3.1-flash-lite`).
- **Massive 401 Resolved**: Diagnosed duplicated whitespace-separated 32-char token paste (`len=65`) in `MASSIVE_API_KEY`; `clean_massive_api_key` resolves `401` → `200 OK`, memoizes Free/Starter `403` L1 snapshot unentitlement to use `/v2/aggs` (`data_freshness="delayed"`, `delay_minutes=15`, zero fabricated spreads), respects 5 RPM via 60s `429` cooldown, and `MarketDataRouter` prefers real-time feeds during open US sessions.
- **iOS 26 & EAS Build**: Added `LIVE WIRE` / `DELAYED RSS` badges, publication timestamps, tappable `$SYMBOL` chips, and external source links on `NewsCard`; added `FreshnessBadge` + on-demand snapshot loading on `TickerDetailScreen`; hard-locked `includeSynthetic: false` on `SignalPerformanceScreen`; added `expo-secure-store` optional Bearer token support; and prepared `app.config.ts`, `eas.json`, and `docs/EAS_IOS26_BUILD.md`.

## Remaining Credentials & External Steps
1. **Valid Raw `GEMINI_API_KEY` (`AIza...`, 39 chars — Required for live AI calls)**: Forensic inspection found the current `GEMINI_API_KEY` in the environment is a 220-character non-`AIza` string (rejected by `generativelanguage.googleapis.com` with `400 API_KEY_INVALID`). Replace it with a raw 39-character `AIzaSy...` key from `https://aistudio.google.com/apikey` to activate live Gemini analysis immediately.
2. **Expo EAS Production `.ipa` Build & iOS 26 Runtime Verification**: `ios-app/app.config.ts` and `ios-app/eas.json` are production-ready (`docs/EAS_IOS26_BUILD.md`), awaiting Apple Developer Program credentials (`appleId`, `ascAppId`, `appleTeamId`, APNs `.p8` key) and `EXPO_TOKEN` to run `eas build --platform ios --profile production` (no `.ipa` is claimed until EAS Build completes).
3. **Optional `BENZINGA_API_KEY` & Phase 2 Discord Bot**: Optional and non-blocking.
