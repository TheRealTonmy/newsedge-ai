# NEWSEDGE AI Architect — Progress Report & Verification Status

**Last Updated**: 2026-12-21  
**Architecture Mode**: **Free-First (`GEMINI_API_KEY` primary; zero mandatory Benzinga/OpenAI/Finnhub/Massive keys)**  
**Target Platform**: iOS 26.0+ exclusive (Expo SDK 58 / React Native 0.88.2 / TypeScript)

## Milestone Status

| # | Milestone | Status | Verification Evidence |
|---|-----------|--------|-----------------------|
| 1 | Gemini Free-Tier Migration (`google-genai 3.12.0`, `openai` uninstalled) | Verified | `pip uninstall -y openai`, `google-genai 3.12.0` installed; default `gemini-3.5-flash-lite` (verified 15 RPM / 250K TPM / 500 RPD free tier) |
| 2 | Mandatory Benzinga & OpenAI Dependencies Removed | Verified | App starts cleanly & `GET /api/v1/health` returns `status: "ok"` with `benzinga_configured: false`, `openai_configured: false` |
| 3 | Free Financial News Integration (SEC EDGAR, Company IR Wires, FDA, MarketWatch, CNBC, Yahoo Ticker RSS) | Verified Live | Live smoke: SEC EDGAR `105` filings, Financial RSS `99` articles; background worker ingested `364` live raw items (`stream:dlq: 0`) |
| 4 | Free Market Data Router & Freshness Honesty (`YahooFinance` -> `CNBC` -> optional `Massive`/`Finnhub`) | Verified Live | Live smoke: `NVDA` Yahoo `141.22` (`rvol=1.143`, `atr14=7.8043`, `spread=None`), CNBC `140.15` (`pre_market`); delayed-tape downgrade (`BUY -> WATCH` at `>=15m` delay) verified |
| 5 | Free-Tier Quota Guard, Redis Cache, Batching & Deferred Retry Queue | Verified | `QuotaManager` (midnight PT reset), cluster/hash cache, deterministic pre-filter, batch size 5, `queue:ai:deferred` recovery, zero paid fallback |
| 6 | Alembic Migration `0002_free_first_architecture` + Monitoring Dashboard API | Verified | `alembic upgrade head` succeeded; `GET /api/v1/monitoring/dashboard` verified live |
| 7 | Full Backend Test Suite (`pytest -v`) | Verified | **34/34 passed, 0 failed, 0 warnings** (7.28s) |
| 8 | iOS 26.0+ App Monitoring Dashboard & `FreshnessBadge` | Verified (JS/Config/Export) | `tsc --noEmit` (**0 errors**); Jest (**5/5 suites, 9/9 tests passed**); `expo export --platform ios` (2.6 MB Hermes bundle, 1,232 modules) |
| 9 | Phase 2 — Discord Outbound Signal Worker | Deferred (Phase 2) | `DISCORD_WEBHOOK_URL` hook reserved |

## Verified Gemini Free-Tier Model Limits (Google AI Studio, Dec 2026)

| Model | Free Tier Price | RPM | Input TPM | RPD (Resets Midnight PT) | Status |
|-------|----------------|-----|-----------|--------------------------|--------|
| **`gemini-3.5-flash-lite`** *(Default)* | `$0.00 / $0.00` | 15 | 250,000 | 500 | Active |
| `gemini-3.1-flash-lite` | `$0.00 / $0.00` | 15 | 250,000 | 500 | Active |
| `gemini-3.8-flash` | `$0.00 / $0.00` | 5 | 250,000 | 20 | Active |
| `gemini-2.5-flash`, `gemini-3.7-flash` | — | — | — | — | Deprecated (avoid) |

## Remaining External Items (Not Yet Claimed Complete)

1. **`GEMINI_API_KEY`**: Not yet set in this VM environment — add your free Google AI Studio key below to enable live Gemini catalyst extraction. Free news ingestion and market data are already running live.
2. **Native iOS 26 Binary / Simulator Runtime Verification**: Still requires Expo EAS Build or macOS Xcode 26 to compile `.ipa` and verify runtime on an iOS 26 simulator or physical iPhone.
3. **Phase 2 Discord Alerts**: Dedicated Redis consumer (`cg:discord`) for outbound alert embeds.
