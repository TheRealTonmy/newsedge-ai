# NEWSEDGE AI

Real-time AI-powered stock market news intelligence and advisory trading signal iOS 26.0+ application.

> **Advisory Only — Never Executes Trades**: NEWSEDGE AI generates structured `BUY`, `WATCH`, `AVOID`, and `BEARISH` research signals backed by multi-source news verification, deduplication, live market tape validation, and a deterministic 6-Gate Quantitative Signal Engine. It never places orders or connects to brokerage execution APIs.

## Architecture Highlights

- **Primary News**: Benzinga REST v2 + WebSocket news stream (with Finnhub REST + WebSocket secondary & automatic circuit-breaker failover).
- **Market Data**: Massive REST API (`https://api.massive.com`) for real-time snapshots, time-of-day normalized `RVOL`, `ATR-14`, intraday moves, liquidity, and bid-ask spreads.
- **AI Catalyst Extraction**: OpenAI Structured Outputs (`response_format: json_schema`, `temperature: 0.0`) strictly extracts catalyst type, direction, materiality, and dilution/regulatory/going-concern risk flags. **OpenAI never directly emits `BUY` signals.**
- **6-Gate Quantitative Signal Engine**: Deterministic gate audit verifying Source Credibility, News Novelty, Market Reaction & Anti-Chasing, Volume Confirmation (`RVOL`), Liquidity & Spread Safety, and Risk/Dilution Guards.
- **Real-Time Backbone**: Redis 7 Streams (`stream:news:raw` → `stream:news:deduped` → `stream:news:enriched` → `stream:signals:generated`), Redis Pub/Sub (`pubsub:realtime:events`), PostgreSQL 16 persistence, and FastAPI WebSockets (`/ws/v1/stream`).
- **iOS 26.0+ Client**: React Native + Expo SDK 58 + TypeScript targeting `ios.deploymentTarget: "26.0"`, native Liquid Glass surfaces (`expo-glass-effect`) with Reduce Transparency accessibility fallback, Light/Dark mode, native haptics, and Expo/APNs push notifications.

## Documentation

- [Architecture Specification](docs/ARCHITECTURE.md)
- [Progress & Outstanding Tasks](PROGRESS.md)

## Quick Start (Backend)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m app.scripts.seed_tickers
pytest -v
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Quick Start (iOS 26.0+ Client)

```bash
cd ios-app
npm install
npx tsc --noEmit
npm test -- --watchAll=false
npx expo config --type public
```

See [PROGRESS.md](PROGRESS.md) for current verification status and remaining live-credential / EAS iOS 26 build steps.
