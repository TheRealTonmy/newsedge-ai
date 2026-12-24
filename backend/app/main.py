from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from app.api.router import api_router
from app.api.routes.ws import router as ws_router
from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.redis import (
    close_redis_client,
    ensure_stream_groups,
    get_redis_client,
)
from app.core.security import RedisRateLimitMiddleware, SecurityHeadersMiddleware
from app.services.ingestion.benzinga import BenzingaAdapter
from app.services.ingestion.company_ir import CompanyIRWireAdapter
from app.services.ingestion.financial_rss import FinancialRssAdapter
from app.services.ingestion.finnhub import FinnhubAdapter
from app.services.ingestion.orchestrator import IngestionOrchestrator
from app.services.ingestion.sec_edgar import SecEdgarAdapter
from app.services.pipeline.stream_pipeline import StreamPipeline

logger = logging.getLogger(__name__)


async def _background_worker_loop(stop_event: asyncio.Event) -> None:
    """Poll free authoritative news sources (+ optional providers) and drain Redis Streams."""
    settings = get_settings()
    redis = get_redis_client()
    orchestrator = IngestionOrchestrator(
        providers=[
            SecEdgarAdapter(settings, redis=redis),
            CompanyIRWireAdapter(settings, redis=redis),
            FinancialRssAdapter(settings),
            FinnhubAdapter(settings),  # optional
            BenzingaAdapter(settings),  # optional
        ],
        redis=redis,
    )
    pipeline = StreamPipeline(settings)
    session_factory = get_session_factory()

    while not stop_event.is_set():
        try:
            events, _statuses = await orchestrator.poll_once()
            for ev in events:
                await pipeline.enqueue_raw_news(redis, ev)
            async with session_factory() as session:
                await pipeline.drain_all_stages(session, redis, consumer_name="bg-worker")
        except Exception as exc:
            logger.exception("Background worker tick failed: %s", exc)
        await asyncio.sleep(max(15, settings.news_poll_interval_seconds))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    try:
        redis = get_redis_client()
        await ensure_stream_groups(redis)
    except Exception as exc:
        logger.warning("Redis stream bootstrap warning at startup: %s", exc)

    stop_event = asyncio.Event()
    worker_task: asyncio.Task | None = None
    if settings.enable_background_workers:
        worker_task = asyncio.create_task(_background_worker_loop(stop_event))

    yield

    stop_event.set()
    if worker_task is not None:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    await close_redis_client()
    await dispose_engine()


_ROOT_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>NEWSEDGE AI — Live Backend</title>
  <style>
    :root { color-scheme: dark; }
    * { box-sizing: border-box; }
    body {
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif;
      background: #07101f; color: #f4f7ff; padding: 20px 16px 48px;
    }
    .wrap { max-width: 720px; margin: 0 auto; }
    .card {
      background: rgba(17, 29, 52, 0.86); border: 1px solid rgba(90, 145, 255, 0.22);
      border-radius: 18px; padding: 16px; margin-bottom: 14px;
      backdrop-filter: blur(16px);
    }
    h1 { font-size: 22px; margin: 0 0 6px; letter-spacing: -0.3px; }
    h2 { font-size: 15px; margin: 0 0 10px; color: #d8e4ff; }
    p { margin: 0 0 10px; color: #a9bad9; font-size: 13px; line-height: 1.45; }
    .pills { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    .pill {
      font-size: 11px; font-weight: 700; padding: 5px 10px; border-radius: 999px;
      background: rgba(48, 209, 88, 0.16); color: #30d158; border: 1px solid rgba(48, 209, 88, 0.35);
    }
    .pill.blue { background: rgba(10, 132, 255, 0.16); color: #64b5ff; border-color: rgba(10, 132, 255, 0.35); }
    .pill.warn { background: rgba(255, 159, 10, 0.16); color: #ff9f0a; border-color: rgba(255, 159, 10, 0.35); }
    .url-box {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px;
      background: #0b162a; border: 1px solid rgba(255,255,255,0.12); border-radius: 10px;
      padding: 10px 12px; word-break: break-all; color: #dbe9ff; margin-bottom: 10px;
    }
    .btn {
      width: 100%; border: 0; border-radius: 12px; padding: 12px 14px; font-size: 14px;
      font-weight: 700; background: #0a84ff; color: #fff; cursor: pointer;
    }
    .btn:active { opacity: 0.85; }
    .links { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; }
    .links a { color: #64b5ff; font-size: 13px; font-weight: 600; text-decoration: none; }
    .item { padding: 10px 0; border-top: 1px solid rgba(255,255,255,0.08); }
    .item:first-of-type { border-top: 0; padding-top: 0; }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .sym { font-weight: 800; color: #64b5ff; font-size: 14px; }
    .verdict { font-size: 11px; font-weight: 800; padding: 3px 8px; border-radius: 999px; }
    .BUY { background: rgba(48,209,88,0.2); color: #30d158; }
    .BEARISH { background: rgba(255,69,58,0.2); color: #ff453a; }
    .WATCH { background: rgba(255,159,10,0.2); color: #ff9f0a; }
    .AVOID { background: rgba(142,142,147,0.22); color: #c7c7cc; }
    .hl { font-size: 13px; color: #eef3ff; margin-top: 4px; line-height: 1.35; }
    .meta { font-size: 11px; color: #8da2c6; margin-top: 3px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>NEWSEDGE AI — Live Backend</h1>
      <p>Real-time Google Gemini financial news intelligence &amp; 6-gate advisory signal engine (advisory only, never executes trades).</p>
      <div class="pills" id="status-pills">
        <span class="pill blue">Checking live status...</span>
      </div>
    </div>

    <div class="card">
      <h2>Connect Your iPhone App</h2>
      <p>Paste this URL in the NEWSEDGE AI iPhone app under <strong>System → Backend Endpoint</strong> and tap <strong>Save &amp; Refresh Monitoring Dashboard</strong>.</p>
      <div class="url-box" id="origin-url"></div>
      <button class="btn" id="copy-btn" type="button">Copy Backend URL</button>
      <div class="links">
        <a href="/api/v1/health">Health JSON</a>
        <a href="/api/v1/monitoring/dashboard">Monitoring JSON</a>
        <a href="/api/v1/signals">Signals JSON</a>
        <a href="/api/v1/news">News JSON</a>
        <a href="/docs">API Docs</a>
      </div>
    </div>

    <div class="card">
      <h2>Latest Live Signals</h2>
      <div id="signals-list"><p>Loading live signals...</p></div>
    </div>

    <div class="card">
      <h2>Latest Breaking Wire</h2>
      <div id="news-list"><p>Loading breaking wire...</p></div>
    </div>
  </div>
  <script>
    const origin = window.location.origin;
    document.getElementById('origin-url').textContent = origin;
    document.getElementById('copy-btn').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(origin);
        document.getElementById('copy-btn').textContent = 'Copied! Paste into iPhone System tab';
      } catch {
        document.getElementById('copy-btn').textContent = 'Select & copy URL above';
      }
    });
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    async function load() {
      try {
        const [h, d, sigs, news] = await Promise.all([
          fetch('/api/v1/health').then(r => r.json()),
          fetch('/api/v1/monitoring/dashboard').then(r => r.json()),
          fetch('/api/v1/signals?limit=8&include_synthetic=false').then(r => r.json()),
          fetch('/api/v1/news?limit=8&include_synthetic=false').then(r => r.json()),
        ]);
        const pills = [];
        pills.push(`<span class="pill">API ${esc((h.status || 'ok').toUpperCase())}</span>`);
        const aiOk = d.ai_provider && d.ai_provider.status === 'active';
        pills.push(`<span class="pill ${aiOk ? '' : 'warn'}">GEMINI ${esc((d.ai_provider?.status || 'unknown').toUpperCase())} (${esc(d.ai_provider?.rpd_used ?? 0)}/${esc(d.ai_provider?.rpd_limit ?? 500)})</span>`);
        pills.push(`<span class="pill blue">PG ${esc((h.postgres || '').toUpperCase())} • REDIS ${esc((h.redis || '').toUpperCase())}</span>`);
        document.getElementById('status-pills').innerHTML = pills.join('');

        const sigItems = sigs.items || [];
        document.getElementById('signals-list').innerHTML = sigItems.length
          ? sigItems.map(s => `
              <div class="item">
                <div class="row">
                  <span class="sym">$${esc(s.symbol)}</span>
                  <span class="verdict ${esc(s.signal_type)}">${esc(s.signal_type)} • ${Number(s.composite_score || 0).toFixed(1)}</span>
                </div>
                <div class="hl">${esc(s.headline)}</div>
                <div class="meta">${esc(s.source_name || '')} • ${esc(s.ai_provider_model || 'gemini')}</div>
              </div>`).join('')
          : '<p>Live ingestion is warming up — refresh in 15–30 seconds as SEC EDGAR / IR / RSS events are analyzed by Gemini.</p>';

        const newsItems = news.items || [];
        document.getElementById('news-list').innerHTML = newsItems.length
          ? newsItems.map(n => `
              <div class="item">
                <div class="hl">${esc(n.headline)}</div>
                <div class="meta">${esc(n.source_name || n.provider)} • ${esc(n.published_at || '')}</div>
              </div>`).join('')
          : '<p>Polling SEC EDGAR, Company IR wires, and Financial RSS...</p>';
      } catch (e) {
        document.getElementById('status-pills').innerHTML = `<span class="pill warn">Error loading status: ${esc(e)}</span>`;
      }
    }
    load();
  </script>
</body>
</html>
"""


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="NEWSEDGE AI Architect API",
        version="2.0.0",
        description=(
            "Free-first real-time financial news intelligence powered by Google Gemini "
            "Free Tier, SEC EDGAR, official IR/RSS wires, Yahoo/CNBC market data, and "
            "deterministic 6-Gate advisory signals. Never executes trades."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=not ("*" in settings.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RedisRateLimitMiddleware)

    @app.get("/", include_in_schema=False)
    async def root(request: Request):
        accept = request.headers.get("accept", "")
        if "text/html" in accept.lower():
            return HTMLResponse(content=_ROOT_HTML)
        return JSONResponse(
            content={
                "service": "newsedge-ai-backend",
                "status": "ok",
                "active_ai_provider": "gemini",
                "endpoints": {
                    "health": "/api/v1/health",
                    "monitoring": "/api/v1/monitoring/dashboard",
                    "signals": "/api/v1/signals",
                    "news": "/api/v1/news",
                    "websocket": "/ws/v1/stream",
                    "docs": "/docs",
                },
            }
        )

    app.include_router(api_router)
    app.include_router(ws_router)
    return app


app = create_app()
