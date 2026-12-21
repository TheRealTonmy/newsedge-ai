# NEWSEDGE AI — System Architecture & Technical Specification

**Version**: 1.0  
**Orchestrator**: Carbon High  
**Implementation**: Neon High  
**Platform**: iOS 26.0+ Exclusive (Expo SDK 58 / React Native / TypeScript)  
**Backend**: Python 3.12 / FastAPI / PostgreSQL 16 / Redis 7 Streams & Pub/Sub

---

## 1. Non-Negotiable Core Principles

1. **Advisory Only (No Trade Execution)**: Zero brokerage or order-execution code exists anywhere in the repository. Every signal carries `advisory_only: true`.
2. **No Fabricated Data**: Never invent news, stock prices, market caps, win rates, or performance statistics. Missing external API keys cleanly disable that live provider (`"unconfigured"`).
3. **Synthetic Data Isolation**: Synthetic test fixtures carry `is_synthetic: true` and `data_source_label: "[SYNTHETIC TEST DATA]"`, are gated behind `ALLOW_SYNTHETIC_REPLAY=true`, and are **excluded by default** from all REST feeds, WebSocket streams, and push notifications.
4. **No Headline-Only `BUY` Signals**: OpenAI only extracts structured catalyst facts and risk flags. A deterministic **6-Gate Quantitative Signal Engine** controls final signal classification (`BUY`, `WATCH`, `AVOID`, `BEARISH`).
5. **iOS 26.0+ Native Standards**: Minimum deployment target `26.0`, Liquid Glass surfaces (`expo-glass-effect`) with Reduce Transparency fallback, Light/Dark mode, native haptics, and Expo/APNs push notifications.

---

## 2. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Providers["External Live Providers"]
        BZ["Benzinga API (Primary)\nREST v2 + WS v1"]
        FH["Finnhub API (Secondary)\nREST v1 + WS"]
        MV["Massive API\n(api.massive.com)"]
        OA["OpenAI API\nStructured JSON Outputs"]
        APNS["Expo Push / APNs\n(Time-Sensitive Alerts)"]
    end

    subgraph Pipeline["Redis 7 Streams & Workers"]
        ORCH["Ingestion Orchestrator\n+ Circuit Breaker"]
        S1["stream:news:raw\ncg:dedup"]
        DEDUP["L1/L2/L3 Deduplicator\n+ Ticker Disambiguator"]
        S2["stream:news:deduped\ncg:enrich"]
        MKT["Market Enrichment\n+ 5s Redis Cache"]
        S3["stream:news:enriched\ncg:signal"]
        AI["Catalyst Analyzer\n+ 6-Gate Signal Engine"]
        S4["stream:signals:generated\ncg:notify"]
        PUSH["Push Dispatcher\n+ 15m Cooldown"]
        DLQ["stream:dlq"]
        PUB["pubsub:realtime:events"]
    end

    subgraph Storage["Persistence & API"]
        PG[("PostgreSQL 16\n11 Normalized Tables")]
        API["FastAPI REST + WS Hub\n(/api/v1/* & /ws/v1/stream)"]
    end

    subgraph Client["iOS 26.0+ Client"]
        IOS["NEWSEDGE AI App\nExpo SDK 58 + Liquid Glass"]
        DISC["Phase 2: Discord\nOutbound Signal Worker"]
    end

    BZ --> ORCH
    FH -.->|"Failover / Cross-Check"| ORCH
    ORCH --> S1 --> DEDUP
    DEDUP --> PG
    DEDUP --> PUB
    DEDUP --> S2 --> MKT
    MV --> MKT
    MKT --> PG
    MKT --> S3 --> AI
    OA --> AI
    AI --> PG
    AI --> PUB
    AI --> S4 --> PUSH
    PUSH --> APNS --> IOS
    PUSH -.->|"Phase 2"| DISC
    DEDUP -.-> DLQ
    MKT -.-> DLQ
    AI -.-> DLQ
    PUB --> API
    PG --> API
    API <-->|"HTTPS + WSS"| IOS
```

---

## 3. Repository Folder Structure

```text
newsedge-ai/
├── .gitignore
├── .env.example
├── docker-compose.yml
├── README.md
├── PROGRESS.md
├── docs/
│   └── ARCHITECTURE.md
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   │       └── 0001_initial_newsedge_schema.py
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── redis.py
│   │   │   └── security.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── base.py
│   │   │   ├── market.py
│   │   │   ├── news.py
│   │   │   ├── signal.py
│   │   │   └── notification.py
│   │   ├── schemas/
│   │   │   ├── common.py
│   │   │   ├── news.py
│   │   │   ├── market.py
│   │   │   ├── signal.py
│   │   │   └── notification.py
│   │   ├── services/
│   │   │   ├── ingestion/
│   │   │   │   ├── base.py
│   │   │   │   ├── benzinga.py
│   │   │   │   ├── finnhub.py
│   │   │   │   ├── orchestrator.py
│   │   │   │   └── synthetic.py
│   │   │   ├── processing/
│   │   │   │   ├── deduplicator.py
│   │   │   │   └── ticker_extractor.py
│   │   │   ├── market/
│   │   │   │   └── massive_client.py
│   │   │   ├── ai/
│   │   │   │   └── catalyst_analyzer.py
│   │   │   ├── signals/
│   │   │   │   └── signal_engine.py
│   │   │   ├── notifications/
│   │   │   │   └── push_dispatcher.py
│   │   │   └── pipeline/
│   │   │       └── stream_pipeline.py
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   ├── router.py
│   │   │   └── routes/
│   │   │       ├── health.py
│   │   │       ├── signals.py
│   │   │       ├── news.py
│   │   │       ├── tickers.py
│   │   │       ├── watchlist.py
│   │   │       ├── notifications.py
│   │   │       ├── dev_replay.py
│   │   │       └── ws.py
│   │   └── scripts/
│   │       └── seed_tickers.py
│   └── tests/
│       ├── conftest.py
│       ├── test_infra_schema.py
│       ├── test_ingestion_dedup_tickers.py
│       ├── test_market_data.py
│       ├── test_signal_engine.py
│       ├── test_e2e_pipeline.py
│       └── test_notifications_security.py
└── ios-app/
    ├── package.json
    ├── tsconfig.json
    ├── app.config.ts
    ├── eas.json
    ├── jest.config.js
    ├── app/
    │   ├── _layout.tsx
    │   ├── (tabs)/
    │   │   ├── _layout.tsx
    │   │   ├── index.tsx        # Live Signals
    │   │   ├── news.tsx         # Breaking Wire
    │   │   ├── watchlist.tsx    # Watchlist
    │   │   ├── alerts.tsx       # Push Alerts
    │   │   └── settings.tsx     # System Health & Dev Replay
    │   ├── signal/
    │   │   └── [id].tsx         # Signal Detail + 6-Gate Audit
    │   └── ticker/
    │       └── [symbol].tsx     # Ticker Intelligence
    ├── src/
    │   ├── types/api.ts
    │   ├── theme/
    │   │   ├── tokens.ts
    │   │   └── useAppTheme.ts
    │   ├── services/
    │   │   ├── apiClient.ts
    │   │   ├── wsClient.ts
    │   │   └── notifications.ts
    │   ├── store/useNewsEdgeStore.ts
    │   └── components/
    │       ├── glass/LiquidGlassSurface.tsx
    │       ├── badges/SignalBadge.tsx
    │       ├── badges/SyntheticBanner.tsx
    │       ├── cards/SignalCard.tsx
    │       ├── cards/NewsCard.tsx
    │       ├── audit/GateAuditPanel.tsx
    │       └── common/StatusPill.tsx
    └── __tests__/
        ├── LiquidGlassSurface.test.tsx
        ├── SignalCard.test.tsx
        ├── GateAuditPanel.test.tsx
        └── useNewsEdgeStore.test.ts
```

---

## 4. PostgreSQL 16 Database Schema

```sql
CREATE TABLE tickers (
    symbol VARCHAR(16) PRIMARY KEY,
    company_name VARCHAR(255) NOT NULL,
    exchange VARCHAR(32) NOT NULL,
    sector VARCHAR(128),
    market_cap NUMERIC(20, 2),
    aliases JSONB NOT NULL DEFAULT '[]'::jsonb,
    requires_qualifier BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE story_clusters (
    id UUID PRIMARY KEY,
    canonical_headline TEXT NOT NULL,
    simhash BIGINT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    article_count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_story_clusters_last_seen ON story_clusters (last_seen_at DESC);

CREATE TABLE news_articles (
    id UUID PRIMARY KEY,
    provider VARCHAR(32) NOT NULL CHECK (provider IN ('benzinga', 'finnhub', 'synthetic_fixture')),
    external_id VARCHAR(255) NOT NULL,
    url TEXT,
    url_hash VARCHAR(64),
    headline TEXT NOT NULL,
    teaser TEXT,
    body TEXT,
    author VARCHAR(255),
    source_name VARCHAR(128) NOT NULL,
    source_credibility_tier INTEGER NOT NULL,
    source_credibility_score DOUBLE PRECISION NOT NULL,
    published_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    story_cluster_id UUID REFERENCES story_clusters(id) ON DELETE SET NULL,
    novelty_score DOUBLE PRECISION NOT NULL,
    is_recap BOOLEAN NOT NULL DEFAULT FALSE,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    data_source_label VARCHAR(64),
    CONSTRAINT uq_news_provider_external UNIQUE (provider, external_id)
);
CREATE INDEX idx_news_published ON news_articles (published_at DESC);
CREATE INDEX idx_news_url_hash ON news_articles (url_hash);
CREATE INDEX idx_news_synthetic ON news_articles (is_synthetic, published_at DESC);

CREATE TABLE article_tickers (
    article_id UUID REFERENCES news_articles(id) ON DELETE CASCADE,
    symbol VARCHAR(16) REFERENCES tickers(symbol) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL CHECK (role IN ('primary', 'mentioned')),
    confidence DOUBLE PRECISION NOT NULL,
    extraction_method VARCHAR(64) NOT NULL,
    PRIMARY KEY (article_id, symbol)
);

CREATE TABLE market_snapshots (
    id UUID PRIMARY KEY,
    symbol VARCHAR(16) NOT NULL REFERENCES tickers(symbol) ON DELETE CASCADE,
    provider VARCHAR(32) NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    market_session VARCHAR(24) NOT NULL CHECK (market_session IN ('pre_market', 'regular', 'after_hours', 'closed')),
    last_price NUMERIC(14, 4),
    prev_close NUMERIC(14, 4),
    open_price NUMERIC(14, 4),
    high_price NUMERIC(14, 4),
    low_price NUMERIC(14, 4),
    vwap NUMERIC(14, 4),
    atr_14 NUMERIC(14, 4),
    bid_price NUMERIC(14, 4),
    ask_price NUMERIC(14, 4),
    bid_ask_spread_pct DOUBLE PRECISION,
    day_volume BIGINT,
    avg_daily_volume_20d BIGINT,
    avg_daily_dollar_volume_20d NUMERIC(20, 2),
    rvol DOUBLE PRECISION,
    vol_5m_ratio DOUBLE PRECISION,
    price_move_5m_pct DOUBLE PRECISION,
    price_move_30m_pct DOUBLE PRECISION,
    day_change_pct DOUBLE PRECISION,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    data_source_label VARCHAR(64)
);
CREATE INDEX idx_market_snapshots_symbol_time ON market_snapshots (symbol, captured_at DESC);

CREATE TABLE catalyst_analyses (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES news_articles(id) ON DELETE CASCADE,
    symbol VARCHAR(16) NOT NULL REFERENCES tickers(symbol) ON DELETE CASCADE,
    model_name VARCHAR(64) NOT NULL,
    catalyst_type VARCHAR(48) NOT NULL,
    direction VARCHAR(16) NOT NULL CHECK (direction IN ('BULLISH', 'BEARISH', 'NEUTRAL', 'MIXED')),
    materiality_score DOUBLE PRECISION NOT NULL,
    priced_in_assessment VARCHAR(32) NOT NULL,
    has_dilution_risk BOOLEAN NOT NULL DEFAULT FALSE,
    has_regulatory_risk BOOLEAN NOT NULL DEFAULT FALSE,
    has_going_concern_risk BOOLEAN NOT NULL DEFAULT FALSE,
    key_facts JSONB NOT NULL DEFAULT '[]'::jsonb,
    risk_factors JSONB NOT NULL DEFAULT '[]'::jsonb,
    reasoning_summary TEXT NOT NULL,
    llm_confidence DOUBLE PRECISION NOT NULL,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_catalyst_article_symbol UNIQUE (article_id, symbol)
);

CREATE TABLE trading_signals (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES news_articles(id) ON DELETE CASCADE,
    catalyst_id UUID NOT NULL REFERENCES catalyst_analyses(id) ON DELETE CASCADE,
    market_snapshot_id UUID REFERENCES market_snapshots(id) ON DELETE SET NULL,
    symbol VARCHAR(16) NOT NULL REFERENCES tickers(symbol) ON DELETE CASCADE,
    signal_type VARCHAR(16) NOT NULL CHECK (signal_type IN ('BUY', 'WATCH', 'AVOID', 'BEARISH')),
    composite_score DOUBLE PRECISION NOT NULL,
    confidence_tier VARCHAR(16) NOT NULL CHECK (confidence_tier IN ('HIGH', 'MEDIUM', 'LOW')),
    credibility_score DOUBLE PRECISION NOT NULL,
    novelty_score DOUBLE PRECISION NOT NULL,
    reaction_score DOUBLE PRECISION NOT NULL,
    volume_score DOUBLE PRECISION NOT NULL,
    liquidity_score DOUBLE PRECISION NOT NULL,
    risk_safety_score DOUBLE PRECISION NOT NULL,
    gate_passed_all BOOLEAN NOT NULL,
    gate_audit JSONB NOT NULL,
    primary_reason TEXT NOT NULL,
    advisory_only BOOLEAN NOT NULL DEFAULT TRUE,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    data_source_label VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_signal_article_symbol UNIQUE (article_id, symbol)
);
CREATE INDEX idx_signals_created ON trading_signals (created_at DESC);
CREATE INDEX idx_signals_type_synthetic ON trading_signals (signal_type, is_synthetic, created_at DESC);
CREATE INDEX idx_signals_symbol_created ON trading_signals (symbol, created_at DESC);

CREATE TABLE device_push_tokens (
    id UUID PRIMARY KEY,
    device_id VARCHAR(128) UNIQUE NOT NULL,
    expo_push_token VARCHAR(255),
    apns_device_token VARCHAR(255),
    ios_version VARCHAR(32),
    min_signal_score DOUBLE PRECISION NOT NULL DEFAULT 75.0,
    signal_types JSONB NOT NULL DEFAULT '["BUY","BEARISH"]'::jsonb,
    watchlist_only BOOLEAN NOT NULL DEFAULT FALSE,
    quiet_hours_start INTEGER,
    quiet_hours_end INTEGER,
    include_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE watchlist_items (
    device_id VARCHAR(128) NOT NULL,
    symbol VARCHAR(16) NOT NULL REFERENCES tickers(symbol) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (device_id, symbol)
);

CREATE TABLE notification_deliveries (
    id UUID PRIMARY KEY,
    signal_id UUID NOT NULL REFERENCES trading_signals(id) ON DELETE CASCADE,
    device_id VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    provider_ticket_id VARCHAR(128),
    error_message TEXT,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ingestion_cursors (
    provider VARCHAR(32) PRIMARY KEY,
    last_cursor VARCHAR(255),
    last_polled_at TIMESTAMPTZ,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    circuit_state VARCHAR(16) NOT NULL DEFAULT 'CLOSED'
);
```

---

## 5. External API Integration Plan

| Provider | Role | Transport & Endpoints | Auth | Resilience & Rate Handling |
|----------|------|----------------------|------|---------------------------|
| **Benzinga** | Primary news | REST `GET https://api.benzinga.com/api/v2/news` (`updatedSince`/`publishedSince`, `displayOutput=full`, `pageSize=50`); WS `wss://api.benzinga.com/api/v1/news/stream` | `token` query param | 30s WS heartbeat ping, exponential backoff, circuit breaker (`OPEN` after 3 consecutive errors) |
| **Finnhub** | Secondary news & failover | REST `GET https://finnhub.io/api/v1/news?category=general` & `/company-news`; WS `wss://ws.finnhub.io` | `X-Finnhub-Token` header / `token` query param | Runs concurrently for cross-source verification; auto-takes over when Benzinga circuit opens |
| **Massive** (ex-Polygon.io) | Market data | REST `https://api.massive.com`: `/v2/snapshot/locale/us/markets/stocks/tickers/{ticker}`, `/v2/aggs/ticker/{ticker}/range/1/minute/{from}/{to}`, `/v2/aggs/ticker/{ticker}/range/1/day/{from}/{to}`, `/v3/reference/tickers` | `Authorization: Bearer $MASSIVE_API_KEY` | 5s Redis snapshot cache (`cache:massive:snapshot:{symbol}`); returns `None` when unconfigured |
| **OpenAI API** | Catalyst extraction | `AsyncOpenAI` Chat Completions with strict `response_format={"type": "json_schema"}`, `temperature=0.0` | `OPENAI_API_KEY` | Timeout guard; skips live AI emission if key missing (never fabricates analysis) |
| **Expo / APNs** | iOS 26 Push | `POST https://exp.host/--/api/v2/push/send` (`interruption-level: "time-sensitive"`) | Optional `EXPO_ACCESS_TOKEN` | 15m Redis cooldown per `(device_id, symbol, signal_type)`, auto-disables `DeviceNotRegistered` |

---

## 6. News Ingestion, Deduplication & Ticker Extraction Pipeline

```mermaid
flowchart TD
    RAW["Incoming Article\n(Benzinga / Finnhub / Synthetic Fixture)"] --> L1{"L1 Exact Dedup\n(provider, external_id) or url_hash"}
    L1 -- Duplicate --> DROP["Ack & Drop"]
    L1 -- New --> NORM["Normalize Headline\n(Strip HTML, prefixes, cashtags)"]
    NORM --> L2{"L2 Near-Duplicate\n64-bit SimHash <= 10 OR\nToken Jaccard >= 0.62 (24h)"}
    L2 -- Existing Cluster --> ATTACH["Attach story_cluster_id\nIncrement count\nnovelty_score <= 0.30"]
    L2 -- New Story --> CLUSTER["Create story_cluster\nBase age-decayed novelty\nexp(-age_min / 45)"]
    ATTACH --> L3["L3 Recap / Stale Filter\nRegex check -> is_recap=True\nCap novelty <= 0.25"]
    CLUSTER --> L3
    L3 --> TICK["Ticker Extractor\n1. Provider tags (0.92)\n2. (EXCH: SYM) / $SYM (0.98)\n3. Company/alias match (0.85)\n4. Ambiguous English-word guard"]
    TICK --> SAVE["Persist NewsArticle + ArticleTickers\nPublish news.created to Pub/Sub\nEnqueue primary tickers -> stream:news:deduped"]
```

---

## 7. 6-Gate Quantitative Signal Engine

OpenAI **never** outputs `BUY`/`WATCH`/`AVOID`/`BEARISH`. It only outputs a strict `CatalystExtraction` schema. The deterministic `SignalEngine` evaluates 6 gates:

| Gate | Weight | Pass Criteria for `BUY` | Hard Failure / Override |
|------|--------|------------------------|-------------------------|
| **1. Source Credibility** | 18% | `credibility_score >= 0.75` and not `RUMOR_UNVERIFIED` | `< 0.50` on bullish news → `AVOID` |
| **2. News Novelty** | 17% | `novelty_score >= 0.70`, `not is_recap`, `priced_in in (FRESH_CATALYST, PARTIALLY_PRICED_IN)` | Stale/duplicate caps score |
| **3. Market Reaction & Anti-Chasing** | 20% | Live snapshot present (`last_price > 0`); not over-extended (`30m <= 18%`, `day <= 25%`, `|price-vwap|/ATR <= 3.0`); no sell-the-news dump | Missing snapshot → `WATCH`; `30m > 22%` → `AVOID`; `5m < -2%` & `RVOL >= 2` → `AVOID` |
| **4. Volume Confirmation** | 15% | `RVOL >= 1.5x` (time-of-day normalized) OR `vol_5m_ratio >= 2.5x` | Missing/low volume → `WATCH` |
| **5. Liquidity & Spread Safety** | 15% | `price >= $2.00`, `20d Avg $Vol >= $5M`, `spread <= 0.75%` (regular) / `1.50%` (extended) | `price < $1.50`, `$Vol < $2M`, or `spread > 2.0%` → `AVOID` |
| **6. Risk & Dilution Guard** | 15% | Zero dilution, regulatory, or going-concern flags; non-bearish catalyst | Bearish/dilution/CRL/SEC probe → `BEARISH` (if credible/novel/material & liquid) else `AVOID` |

**Final `BUY` Rule**: ALL 6 gates pass AND `direction == "BULLISH"` AND `ticker_role == "primary"` AND `materiality_score >= 72` AND `composite_score >= 75.0`. Otherwise `WATCH` (unless overridden by `BEARISH` or `AVOID`).

---

## 8. iOS 26.0+ Screen Architecture & Liquid Glass Design System

- **Exclusive Target**: `ios.deploymentTarget: "26.0"`, `platforms: ["ios"]`, `newArchEnabled: true`, `userInterfaceStyle: "automatic"`.
- **Liquid Glass Component (`LiquidGlassSurface.tsx`)**: Checks `isLiquidGlassAvailable()` and `isGlassEffectAPIAvailable()` from `expo-glass-effect`, subscribes to `AccessibilityInfo.isReduceTransparencyEnabled()`, never sets `opacity < 1` on `GlassView` or ancestors, and falls back to high-contrast opaque themed surfaces when Reduce Transparency is enabled.
- **Navigation (Expo Router v58)**:
  - `Live Signals` tab (`/`): Real-time WS signal stream, conviction filters (`ALL`, `BUY`, `BEARISH`, `WATCH`, `AVOID`), haptic alerts on high-conviction arrival, unmistakable `[SYNTHETIC TEST DATA]` banners.
  - `Breaking Wire` tab (`/news`): Chronological deduplicated Benzinga/Finnhub wire, novelty `%`, source tier, cluster counts.
  - `Watchlist` tab (`/watchlist`): Searchable ticker universe synced with `/api/v1/watchlist`.
  - `Alerts` tab (`/alerts`): Native iOS 26 notification permissions, APNs/Expo registration, score/type/watchlist/quiet-hours filters, delivery history.
  - `System` tab (`/settings`): Live provider health dashboard, System/Light/Dark theme toggle, API URL config, guarded Developer Synthetic Replay Sandbox.
  - `Signal Detail` (`/signal/[id]`): Full 6-Gate Verification Audit bars, AI Catalyst summary, key facts, risk factors, tape snapshot, source link, mandatory advisory-only disclaimer.
  - `Ticker Intelligence` (`/ticker/[symbol]`): Massive snapshot card (or honest unconfigured state) + ticker signal/news timeline.

---

## 9. Testing Milestones & Phase 2 Roadmap

- **Milestone 1**: PostgreSQL 16 + Redis 7 Streams + Alembic schema (`tests/test_infra_schema.py`).
- **Milestone 2**: Benzinga/Finnhub parsing, circuit-breaker failover, L1/L2/L3 dedup, ambiguous ticker guard (`tests/test_ingestion_dedup_tickers.py`).
- **Milestone 3**: Massive market data client, `RVOL`, `ATR-14`, spread `%`, missing-key safety (`tests/test_market_data.py`).
- **Milestone 4**: 6-Gate Signal Engine — 8 strict adversarial & positive scenarios (`tests/test_signal_engine.py`).
- **Milestone 5 & 6**: End-to-end Redis Streams pipeline, live WebSocket receipt, synthetic isolation, push cooldown, rate limit & security (`tests/test_e2e_pipeline.py`, `tests/test_notifications_security.py`).
- **Milestone 7 & 8**: TypeScript strict check, Jest unit tests, `expo config --type public` asserting `26.0`, `expo prebuild --platform ios --no-install` asserting `IPHONEOS_DEPLOYMENT_TARGET = 26.0`, and `expo export --platform ios` Hermes bundle verification.
- **Milestone 9 (External)**: Connect live API keys; run EAS Build / Xcode 26 native `.ipa` build and test on iOS 26 simulator/physical device.
- **Phase 2**: Dedicated Redis consumer (`cg:discord`) delivering rich advisory embeds to Discord channels using `DISCORD_WEBHOOK_URL` from environment secrets.
