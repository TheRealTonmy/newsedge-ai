# NEWSEDGE AI Architect

Free-first real-time AI stock market news intelligence and advisory trading signal iOS 26.0+ application powered by **Google Gemini Free Tier**.

> **Advisory Only — Never Executes Trades**: NEWSEDGE AI generates structured `BUY`, `WATCH`, `AVOID`, and `BEARISH` research signals backed by multi-source free regulatory/news verification, deduplication, market tape validation, and a deterministic 6-Gate Quantitative Signal Engine.

## Free-First Architecture (Zero Unexpected Spend)

- **Only 1 API Key Needed**: `GEMINI_API_KEY` (Google AI Studio Free Tier — default `gemini-3.5-flash-lite`: 15 RPM / 250K TPM / 500 RPD at `$0.00`).
- **No Mandatory Paid Dependencies**:
  - `BENZINGA_API_KEY` is strictly optional.
  - `OPENAI_API_KEY` is not required (`openai` package removed from `requirements.txt`).
  - `FINNHUB_API_KEY` and `MASSIVE_API_KEY` are strictly optional enhancements.
- **Free Financial News (Enabled by Default)**:
  - **SEC EDGAR**: Form `8-K`, `6-K`, `S-3` (dilution radar), press releases, and `company_tickers.json` CIK-to-ticker mapping.
  - **Company IR & Official Wires**: GlobeNewswire Public Companies, Business Wire, PR Newswire Financial, FDA Press Releases, plus `robots.txt`-respecting IR feed discovery.
  - **Financial News RSS**: MarketWatch Real-Time & Top Stories, CNBC Top Finance & Earnings, and Yahoo Finance ticker RSS.
- **Free Market Data (Enabled by Default)**:
  - **Yahoo Finance Chart v8** (`query1`/`query2` fallback) for OHLCV, intraday 1m VWAP, 5m/30m reactions, 20d ADV, `ATR-14`, and time-of-day normalized `RVOL`.
  - **CNBC Quote JSON** secondary fallback (including extended-hours quotes).
  - Strict freshness labeling: every quote is tagged `REAL-TIME`, `DELAYED Xm`, or `CACHED Xs` — delayed data (`>=15m`) automatically downgrades `BUY` to `WATCH`.
- **Quota & Cost Protection**:
  - Redis story-cluster & headline SHA-256 caching.
  - Deterministic Python pre-filter bypassing recaps, low-novelty duplicates, and exhibit-only SEC filings (`0` AI tokens).
  - Multi-item batching (`GEMINI_MAX_BATCH_SIZE=5`).
  - Redis `QuotaManager` enforcing RPM/TPM/RPD (midnight PT reset) with deferred retry queue (`queue:ai:deferred`). **Never auto-switches to a paid API.**

## Verification

- Backend (`backend/`): `pytest -v` (**34/34 passed, 0 warnings**).
- iOS 26.0+ App (`ios-app/`): `tsc --noEmit` (0 errors), Jest (**5/5 suites, 9/9 tests passed**), `expo export --platform ios` (clean Hermes bundle).
- Live Monitoring Dashboard: `GET /api/v1/monitoring/dashboard` and System tab in the iOS app.

See [PROGRESS.md](PROGRESS.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full details.
