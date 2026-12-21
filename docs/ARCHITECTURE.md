# NEWSEDGE AI Architect — System Architecture (v2.1 Free-First Gemini + Full Pipeline)

> **Advisory Only**: NEWSEDGE AI provides financial news intelligence and structured quantitative signal audits only. It never executes trades and never connects to brokerage execution APIs.

## 1. Free-First, Provider-Independent Architecture

NEWSEDGE AI runs end-to-end with **one required credential (`GEMINI_API_KEY`)** and zero mandatory paid APIs. Optional providers (`FINNHUB_API_KEY`, `MASSIVE_API_KEY`, `BENZINGA_API_KEY`, `OPENAI_API_KEY`) plug in cleanly without rewriting application logic.

```
[Authoritative Free + Optional News Sources]
  ├── SEC EDGAR (8-K / 6-K / S-3 / PR Atom + CIK->Ticker Map)     [Free, Tier-1]
  ├── Company IR Wires (GlobeNewswire, Business Wire, PRN, FDA)    [Free, Tier-1]
  ├── Financial RSS (MarketWatch, CNBC, Yahoo Ticker RSS)          [Free, Tier-2]
  ├── Finnhub News REST (Optional: FINNHUB_API_KEY)                [Optional]
  └── Benzinga News REST (Optional: BENZINGA_API_KEY)              [Optional]
              │
              ▼
  [Redis Stream: stream:news:raw]
              │ (cg:dedup)
              ▼
  [Stage 1: Deduplication & Ticker Extraction]
  ├── L1 Exact URL / External-ID Hash
  ├── L2 64-bit SimHash + Jaccard Story Clustering
  ├── L3 Recap & Novelty Decay
  ├── Ambiguous English-Word Ticker Guard (ON, IT, A, ALL, NOW, LOW, RUN)
  └── Persists PostgreSQL `news_articles` + Broadcasts WS `news.created`
              │
              ▼
  [Redis Stream: stream:news:deduped]
              │ (cg:enrich)
              ▼
  [Stage 2: Market Data Router + Pre/Post-News Reaction]
  ├── Priority: Massive (Optional L1) -> Yahoo Finance Chart v8 (Free) -> CNBC Quote (Free) -> Finnhub Quote (Optional)
  ├── Strict Freshness Classification: real_time | delayed | cached | synthetic | unavailable
  ├── Pre-News vs. Post-News 1m Bar Comparison (pre_news_price, post_news_price_change_pct, 5m vol ratio)
  └── Persists PostgreSQL `market_snapshots` + Redis TTL Cache
              │
              ▼
  [Redis Stream: stream:news:enriched]
              │ (cg:signal)
              ▼
  [Stage 3: Batched Google Gemini Free Tier + 6-Gate Quantitative Signal Engine]
  ├── Redis Story-Cluster & Headline SHA-256 Cache
  ├── Zero-Token Deterministic Pre-Filter (recaps, duplicates, exhibit-only 8-K)
  ├── QuotaManager (RPM/TPM/RPD midnight PT reset) + `queue:ai:deferred` retry queue (ZERO paid fallback)
  ├── Gemini Structured JSON (`google-genai` v3.x): catalyst_type, materiality, sentiment, priced-in,
  │   bullish_arguments, bearish_arguments, invalidation_conditions, dilution/regulatory/going-concern flags
  ├── Deterministic 6-Gate Signal Engine -> BUY | WATCH | AVOID | BEARISH + risk_level + time_horizon
  └── Persists `catalyst_analyses` & `trading_signals` + Broadcasts WS `signal.created`
              │
              ▼
  [Redis Stream: stream:signals:generated]
              │ (cg:notify)
              ▼
  [Stage 4: Push Dispatcher]
  └── Per-device verdict, score threshold, `alert_tickers`, watchlist-only, quiet hours, 15m cooldown, synthetic isolation
```

## 2. Deterministic 6-Gate Quantitative Signal Engine

No positive headline alone can ever trigger `BUY`. No confidence percentages are ever invented.

| Gate | Weight | Pass Criteria |
| --- | --- | --- |
| 1. Source Credibility | 18% | `credibility >= 0.75` (opinion outlets Tier-3 `0.55` excluded) and not `RUMOR_UNVERIFIED` |
| 2. News Novelty | 17% | `novelty >= 0.50` (`>= 0.70` full), not recap/pundit/listicle, `FRESH_CATALYST` or unextended `PARTIALLY_PRICED_IN` |
| 3. Market Reaction & Anti-Chasing | 20% | Live open/extended session (`market_session != "closed"`), intraday bars present, measurable positive reaction (`>= +0.25%` post-news/5m or `>= +0.40%` 30m), not overextended (`<= +18%` 30m, `<= +25%` day, `<= 3.0 ATR` from VWAP), no post-news sell-the-news dump (`<= -2.0%` on `RVOL >= 1.5`), and tape not delayed `>= 15m` |
| 4. Volume Confirmation | 15% | `RVOL >= 1.5x` or `5m vol ratio >= 2.5x` |
| 5. Liquidity & Spread | 15% | With L1 spread: price `>= $2`, 20d `$vol >= $5M`, spread `<= 0.75%` (regular) / `1.50%` (ext). Without L1 spread (free OHLCV): stricter price `>= $5` & 20d `$vol >= $20M` |
| 6. Risk & 24h Conflict Guard | 15% | No dilution/offering, regulatory probe/FDA CRL, going-concern warning, bearish direction, or conflicting 24h same-ticker `BEARISH`/dilution/regulatory signal |

- **`BUY`** requires: all 6 gates passed, `direction == BULLISH`, `ticker_role == primary` (4+ ticker roundups downgraded to `mentioned`), `materiality >= 72`, `composite >= 75.0`.
- **Dual Deterministic Scoring**: (1) 6-Gate Bullish/Neutral Composite (`18/17/20/15/15/15`); (2) Bearish Severity Score for verified `BEARISH` verdicts (`30% Credibility + 20% Novelty + 30% Materiality + 20% Max(Reaction, Volume)`, capped at `99.0`).
- **`risk_level`** (`LOW` | `MODERATE` | `HIGH` | `EXTREME`) and **`time_horizon`** (`INTRADAY` | `SWING_1_5D` | `MULTI_WEEK` | `EVENT_DRIVEN`) are computed deterministically.

## 3. Database Schema (PostgreSQL 16 + Alembic `0003_signal_enrichment`)

11 tables: `tickers`, `story_clusters`, `news_articles`, `article_tickers`, `market_snapshots`, `catalyst_analyses`, `trading_signals`, `device_push_tokens`, `watchlist_items`, `notification_deliveries`, `ingestion_cursors`.

## 4. iOS 26.0+ Native Client (`ios-app/`)

- **Platform**: React Native `0.88.2`, Expo SDK `58`, React `19.3`, TypeScript, Zustand.
- **Deployment Target**: iOS `26.0` minimum (`platforms: ["ios"]`, `supportsTablet: false`).
- **Liquid Glass**: `LiquidGlassSurface` wraps `expo-glass-effect` with `isLiquidGlassAvailable()`, `isGlassEffectAPIAvailable()`, and `AccessibilityInfo.isReduceTransparencyEnabled()` opaque fallback.
- **Screens**: Live Signals (`index.tsx`), Breaking News (`news.tsx`), Search & Watchlist (`watchlist.tsx`), Push Alerts (`alerts.tsx` with per-ticker, verdict, and threshold controls), System & API Monitoring Dashboard (`settings.tsx`), Signal Audit Detail (`signal/[id].tsx`), Ticker Intelligence (`ticker/[symbol].tsx`), and Historical Signal Performance (`performance.tsx`).
