from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import redis.asyncio as aioredis
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.redis import (
    CG_DEDUP,
    CG_ENRICH,
    CG_NOTIFY,
    CG_SIGNAL,
    STREAM_NEWS_DEDUPED,
    STREAM_NEWS_ENRICHED,
    STREAM_NEWS_RAW,
    STREAM_SIGNALS_GENERATED,
    ensure_stream_groups,
    publish_realtime_event,
    send_to_dlq,
    xack_event,
    xadd_event,
    xreadgroup_events,
)
from app.models.market import MarketSnapshot, Ticker
from app.models.news import ArticleTicker, NewsArticle, StoryCluster
from app.models.signal import CatalystAnalysis, TradingSignal
from app.schemas.market import MarketSnapshotData
from app.schemas.news import (
    SYNTHETIC_DATA_LABEL,
    NewsArticleOut,
    RawNewsEvent,
    TickerLinkOut,
    classify_news_freshness,
)
from app.schemas.signal import TradingSignalOut
from app.services.ai.base import AIAnalysisInput, AIQuotaDeferredError
from app.services.ai.catalyst_analyzer import CatalystAnalyzer
from app.services.market.massive_client import build_synthetic_snapshot
from app.services.market.router import MarketDataRouter
from app.services.notifications.discord_dispatcher import DiscordDispatcher
from app.services.notifications.push_dispatcher import PushDispatcher
from app.services.processing.deduplicator import NewsDeduplicator
from app.services.processing.ticker_extractor import AMBIGUOUS_SYMBOLS, TickerExtractor
from app.services.quota.quota_manager import QuotaManager
from app.services.signals.signal_engine import SignalEngine

logger = logging.getLogger(__name__)

_VALID_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_SEC_COMPANY_RE = re.compile(
    r"(?:(?:8-K|6-K|S-3|10-K|10-Q|4|SC\s*13[DG])(?:/A)?\s*-\s*|—\s*)([^(\[]+?)\s*\(\d{10}\)",
    re.IGNORECASE,
)


def _extract_sec_company_name(headline: str, fallback_symbol: str) -> str:
    match = _SEC_COMPANY_RE.search(headline or "")
    if match:
        cleaned = re.sub(r"^\s*(?:8-K|6-K|S-3|10-K|10-Q)(?:/A)?\s*-\s*", "", match.group(1), flags=re.I)
        cleaned = cleaned.strip(" -—:,")
        if len(cleaned) >= 2:
            return cleaned[:255]
    return fallback_symbol


class StreamPipeline:
    """Orchestrates the 4-stage Free-First Redis Streams intelligence pipeline.

    Stage 1: stream:news:raw          -> cg:dedup  -> Dedup + Ticker Extract -> PostgreSQL + Pub/Sub + stream:news:deduped
    Stage 2: stream:news:deduped      -> cg:enrich -> MarketDataRouter       -> PostgreSQL + stream:news:enriched
    Stage 3: stream:news:enriched     -> cg:signal -> Batched Gemini/AI + 6-Gate Engine -> PostgreSQL + Pub/Sub + stream:signals:generated
                                                      (Quota-exhausted items queued in Redis queue:ai:deferred — ZERO paid fallback!)
    Stage 4: stream:signals:generated -> cg:notify -> Expo/APNs Push + Phase 2 Discord Webhook Dispatcher
    """

    def __init__(
        self,
        settings: Settings,
        market_client: MarketDataRouter | Any | None = None,
        catalyst_analyzer: CatalystAnalyzer | None = None,
        signal_engine: SignalEngine | None = None,
        push_dispatcher: PushDispatcher | None = None,
        discord_dispatcher: DiscordDispatcher | None = None,
    ) -> None:
        self.settings = settings
        self.deduplicator = NewsDeduplicator()
        self.market_client = market_client or MarketDataRouter(settings)
        self.catalyst_analyzer = catalyst_analyzer or CatalystAnalyzer(settings)
        self.signal_engine = signal_engine or SignalEngine()
        self.push_dispatcher = push_dispatcher or PushDispatcher(settings)
        self.discord_dispatcher = discord_dispatcher or DiscordDispatcher(settings)
        self._cached_extractor: TickerExtractor | None = None
        self._extractor_cached_at: float = 0.0
        self._extractor_ttl_seconds: float = 300.0

    async def _get_ticker_extractor(
        self, session: AsyncSession, *, force_refresh: bool = False
    ) -> TickerExtractor:
        now = time.monotonic()
        if (
            force_refresh
            or self._cached_extractor is None
            or (now - self._extractor_cached_at) >= self._extractor_ttl_seconds
        ):
            universe = (
                await session.execute(select(Ticker).where(Ticker.is_active.is_(True)))
            ).scalars().all()
            self._cached_extractor = TickerExtractor(list(universe))
            self._extractor_cached_at = now
        return self._cached_extractor

    async def _ensure_sec_tickers(
        self,
        session: AsyncSession,
        event: RawNewsEvent,
        extractor: TickerExtractor,
    ) -> bool:
        """Auto-upsert authoritative SEC CIK-mapped tickers missing from universe (zero invented prices)."""
        inserted_any = False
        for raw_sym in event.provider_tickers:
            sym = raw_sym.strip().upper()
            if not _VALID_TICKER_RE.match(sym) or sym in extractor.by_symbol:
                continue
            company_name = _extract_sec_company_name(event.headline, sym)
            stmt = (
                pg_insert(Ticker)
                .values(
                    symbol=sym,
                    company_name=company_name,
                    exchange="US",
                    sector=None,
                    market_cap=None,
                    aliases=[],
                    requires_qualifier=(sym in AMBIGUOUS_SYMBOLS),
                    is_active=True,
                )
                .on_conflict_do_nothing(index_elements=[Ticker.symbol])
            )
            await session.execute(stmt)
            inserted_any = True
        if inserted_any:
            await session.flush()
        return inserted_any

    async def enqueue_raw_news(
        self, redis: aioredis.Redis, event: RawNewsEvent
    ) -> str:
        if not event.is_synthetic and event.provider != "synthetic_fixture":
            if await redis.exists(f"dedup:ext:{event.provider}:{event.external_id}"):
                return ""
        return await xadd_event(redis, STREAM_NEWS_RAW, event.model_dump(mode="json"))

    async def drain_all_stages(
        self,
        session: AsyncSession,
        redis: aioredis.Redis,
        consumer_name: str = "worker-1",
    ) -> dict[str, int]:
        await ensure_stream_groups(redis)
        quota = QuotaManager(redis)
        counts = {
            "raw_processed": 0,
            "deduped_articles": 0,
            "duplicates_dropped": 0,
            "enriched_items": 0,
            "signals_generated": 0,
            "ai_deferred": 0,
            "deferred_recovered": 0,
            "notifications_processed": 0,
        }

        # Stage 1: raw -> deduped
        while True:
            batch = await xreadgroup_events(
                redis, STREAM_NEWS_RAW, CG_DEDUP, consumer_name, count=25, block_ms=20
            )
            if not batch:
                break
            for entry_id, payload in batch:
                try:
                    did_emit = await self._process_raw_entry(payload, session, redis)
                    counts["raw_processed"] += 1
                    if did_emit:
                        counts["deduped_articles"] += 1
                    else:
                        counts["duplicates_dropped"] += 1
                except Exception as exc:
                    await session.rollback()
                    logger.exception("Stage 1 error for %s: %s", entry_id, exc)
                    await send_to_dlq(redis, STREAM_NEWS_RAW, entry_id, payload, str(exc))
                finally:
                    await xack_event(redis, STREAM_NEWS_RAW, CG_DEDUP, entry_id)

        # Stage 2: deduped -> enriched
        while True:
            batch = await xreadgroup_events(
                redis, STREAM_NEWS_DEDUPED, CG_ENRICH, consumer_name, count=25, block_ms=20
            )
            if not batch:
                break
            for entry_id, payload in batch:
                try:
                    emitted = await self._process_deduped_entry(payload, session, redis)
                    counts["enriched_items"] += emitted
                except Exception as exc:
                    await session.rollback()
                    logger.exception("Stage 2 error for %s: %s", entry_id, exc)
                    await send_to_dlq(redis, STREAM_NEWS_DEDUPED, entry_id, payload, str(exc))
                finally:
                    await xack_event(redis, STREAM_NEWS_DEDUPED, CG_ENRICH, entry_id)

        # Stage 3A: Re-enqueue any deferred AI items whose quota reset time has arrived
        ready_deferred = await quota.pop_ready_deferred_ai_items(limit=25)
        for deferred_payload in ready_deferred:
            await xadd_event(redis, STREAM_NEWS_ENRICHED, deferred_payload)
            counts["deferred_recovered"] += 1

        # Stage 3B: Collect enriched items & process in Gemini-friendly batches
        enriched_batch: list[tuple[str, dict[str, Any]]] = []
        while True:
            chunk = await xreadgroup_events(
                redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, consumer_name, count=25, block_ms=20
            )
            if not chunk:
                break
            enriched_batch.extend(chunk)
            if len(enriched_batch) >= 50:
                break

        if enriched_batch:
            gen_count, def_count = await self._process_enriched_batch(
                enriched_batch, session, redis, quota
            )
            counts["signals_generated"] += gen_count
            counts["ai_deferred"] += def_count

        # Stage 4: signals -> push notifications & Phase 2 Discord alerts
        try:
            await self.discord_dispatcher.drain_retry_queue(redis)
        except Exception as exc:
            logger.warning("Discord retry queue drain error: %s", exc)
        while True:
            batch = await xreadgroup_events(
                redis, STREAM_SIGNALS_GENERATED, CG_NOTIFY, consumer_name, count=25, block_ms=20
            )
            if not batch:
                break
            for entry_id, payload in batch:
                try:
                    await self._process_signal_notify(payload, session, redis)
                    counts["notifications_processed"] += 1
                except Exception as exc:
                    await session.rollback()
                    logger.exception("Stage 4 error for %s: %s", entry_id, exc)
                    await send_to_dlq(
                        redis, STREAM_SIGNALS_GENERATED, entry_id, payload, str(exc)
                    )
                finally:
                    await xack_event(redis, STREAM_SIGNALS_GENERATED, CG_NOTIFY, entry_id)

        return counts

    async def _process_raw_entry(
        self,
        payload: dict[str, Any],
        session: AsyncSession,
        redis: aioredis.Redis,
    ) -> bool:
        event = RawNewsEvent.model_validate(payload)
        is_syn, syn_label = self.deduplicator.ensure_synthetic_label(event)

        dedup_res = await self.deduplicator.evaluate(event, session, redis)
        if dedup_res.is_exact_duplicate:
            return False

        extractor = await self._get_ticker_extractor(session)
        if event.provider == "sec_edgar" and event.provider_tickers:
            upserted = await self._ensure_sec_tickers(session, event, extractor)
            if upserted:
                extractor = await self._get_ticker_extractor(session, force_refresh=True)
        extracted_tickers = extractor.extract(event)

        article = NewsArticle(
            id=uuid.uuid4(),
            provider=event.provider,
            external_id=event.external_id,
            url=event.url,
            url_hash=dedup_res.url_hash,
            headline=event.headline,
            teaser=event.teaser,
            body=event.body,
            author=event.author,
            source_name=event.source_name,
            source_credibility_tier=dedup_res.source_credibility_tier,
            source_credibility_score=dedup_res.source_credibility_score,
            published_at=event.published_at,
            story_cluster_id=dedup_res.story_cluster_id,
            novelty_score=dedup_res.novelty_score,
            is_recap=dedup_res.is_recap,
            is_synthetic=is_syn,
            data_source_label=syn_label,
        )
        session.add(article)
        await session.flush()

        ticker_links_out: list[TickerLinkOut] = []
        primary_symbols: list[dict[str, Any]] = []
        for t in extracted_tickers:
            link = ArticleTicker(
                article_id=article.id,
                symbol=t.symbol,
                role=t.role,
                confidence=t.confidence,
                extraction_method=t.extraction_method,
            )
            session.add(link)
            ticker_links_out.append(
                TickerLinkOut(
                    symbol=t.symbol,
                    role=t.role,  # type: ignore[arg-type]
                    confidence=t.confidence,
                    extraction_method=t.extraction_method,
                )
            )
            if t.role == "primary":
                primary_symbols.append({"symbol": t.symbol, "role": t.role})

        await session.commit()
        await session.refresh(article)

        cluster_count = dedup_res.cluster_article_count
        if article.story_cluster_id:
            cluster_row = await session.get(StoryCluster, article.story_cluster_id)
            if cluster_row:
                cluster_count = cluster_row.article_count

        news_freshness, lag_seconds = classify_news_freshness(
            provider=article.provider,
            published_at=article.published_at,
            ingested_at=article.ingested_at,
            is_synthetic=article.is_synthetic,
        )
        article_out = NewsArticleOut(
            id=str(article.id),
            provider=article.provider,
            external_id=article.external_id,
            url=article.url,
            headline=article.headline,
            teaser=article.teaser,
            author=article.author,
            source_name=article.source_name,
            source_credibility_tier=article.source_credibility_tier,
            source_credibility_score=article.source_credibility_score,
            published_at=article.published_at,
            ingested_at=article.ingested_at,
            news_freshness=news_freshness,
            ingestion_lag_seconds=lag_seconds,
            story_cluster_id=str(article.story_cluster_id) if article.story_cluster_id else None,
            cluster_article_count=cluster_count,
            novelty_score=article.novelty_score,
            is_recap=article.is_recap,
            is_synthetic=article.is_synthetic,
            data_source_label=article.data_source_label,
            tickers=ticker_links_out,
        )
        await publish_realtime_event(
            redis, "news.created", article_out.model_dump(mode="json")
        )

        for target in primary_symbols[:3]:
            await xadd_event(
                redis,
                STREAM_NEWS_DEDUPED,
                {
                    "article_id": str(article.id),
                    "symbol": target["symbol"],
                    "ticker_role": target["role"],
                    "is_synthetic": is_syn,
                    "synthetic_snapshot": event.synthetic_snapshot if is_syn else None,
                    "synthetic_catalyst_hint": (
                        event.synthetic_catalyst_hint if is_syn else None
                    ),
                },
            )
        return True

    async def _process_deduped_entry(
        self,
        payload: dict[str, Any],
        session: AsyncSession,
        redis: aioredis.Redis,
    ) -> int:
        article_id = uuid.UUID(payload["article_id"])
        symbol = str(payload["symbol"]).upper()
        is_syn = bool(payload.get("is_synthetic", False))

        article_row = await session.get(NewsArticle, article_id)
        ref_time = article_row.published_at if article_row is not None else None

        snapshot_data: MarketSnapshotData | None = None
        if is_syn and payload.get("synthetic_snapshot"):
            snapshot_data = build_synthetic_snapshot(symbol, payload["synthetic_snapshot"])
        else:
            try:
                snapshot_data = await self.market_client.fetch_ticker_snapshot(
                    symbol, redis=redis, reference_time=ref_time
                )
            except TypeError:
                # Backward-compatible with custom test doubles omitting reference_time
                snapshot_data = await self.market_client.fetch_ticker_snapshot(
                    symbol, redis=redis
                )

        snapshot_id: str | None = None
        if snapshot_data is not None:
            snap_row = MarketSnapshot(
                id=uuid.uuid4(),
                symbol=symbol,
                provider=snapshot_data.provider,
                captured_at=snapshot_data.captured_at,
                market_session=snapshot_data.market_session,
                last_price=_dec(snapshot_data.last_price),
                prev_close=_dec(snapshot_data.prev_close),
                open_price=_dec(snapshot_data.open_price),
                high_price=_dec(snapshot_data.high_price),
                low_price=_dec(snapshot_data.low_price),
                vwap=_dec(snapshot_data.vwap),
                atr_14=_dec(snapshot_data.atr_14),
                bid_price=_dec(snapshot_data.bid_price),
                ask_price=_dec(snapshot_data.ask_price),
                bid_ask_spread_pct=snapshot_data.bid_ask_spread_pct,
                day_volume=snapshot_data.day_volume,
                avg_daily_volume_20d=snapshot_data.avg_daily_volume_20d,
                avg_daily_dollar_volume_20d=_dec(snapshot_data.avg_daily_dollar_volume_20d),
                rvol=snapshot_data.rvol,
                vol_5m_ratio=snapshot_data.vol_5m_ratio,
                price_move_5m_pct=snapshot_data.price_move_5m_pct,
                price_move_30m_pct=snapshot_data.price_move_30m_pct,
                day_change_pct=snapshot_data.day_change_pct,
                pre_news_price=_dec(snapshot_data.pre_news_price),
                post_news_price_change_pct=snapshot_data.post_news_price_change_pct,
                pre_news_volume_5m=snapshot_data.pre_news_volume_5m,
                post_news_volume_5m=snapshot_data.post_news_volume_5m,
                post_news_volume_ratio=snapshot_data.post_news_volume_ratio,
                data_freshness=snapshot_data.data_freshness,
                delay_minutes=snapshot_data.delay_minutes,
                as_of_timestamp=snapshot_data.as_of_timestamp,
                served_from_cache=snapshot_data.served_from_cache,
                cache_age_seconds=snapshot_data.cache_age_seconds,
                is_synthetic=snapshot_data.is_synthetic,
                data_source_label=snapshot_data.data_source_label,
            )
            session.add(snap_row)
            await session.commit()
            snapshot_id = str(snap_row.id)

        await xadd_event(
            redis,
            STREAM_NEWS_ENRICHED,
            {
                "article_id": str(article_id),
                "symbol": symbol,
                "ticker_role": payload.get("ticker_role", "primary"),
                "market_snapshot_id": snapshot_id,
                "snapshot": snapshot_data.model_dump(mode="json") if snapshot_data else None,
                "is_synthetic": is_syn,
                "synthetic_catalyst_hint": (
                    payload.get("synthetic_catalyst_hint") if is_syn else None
                ),
            },
        )
        return 1

    async def _process_enriched_batch(
        self,
        enriched_batch: list[tuple[str, dict[str, Any]]],
        session: AsyncSession,
        redis: aioredis.Redis,
        quota: QuotaManager,
    ) -> tuple[int, int]:
        """Run Stage 3 in AI-efficient batches with automatic quota deferral."""
        prepared: list[tuple[str, dict[str, Any], NewsArticle, str, MarketSnapshotData | None, AIAnalysisInput]] = []
        for entry_id, payload in enriched_batch:
            try:
                article_id = uuid.UUID(payload["article_id"])
                symbol = str(payload["symbol"]).upper()
                is_syn = bool(payload.get("is_synthetic", False))

                article = await session.get(NewsArticle, article_id)
                if article is None:
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)
                    continue

                existing_sig = await session.execute(
                    select(TradingSignal.id).where(
                        TradingSignal.article_id == article.id,
                        TradingSignal.symbol == symbol,
                    )
                )
                if existing_sig.scalar_one_or_none() is not None:
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)
                    continue

                snapshot_data = (
                    MarketSnapshotData.model_validate(payload["snapshot"])
                    if payload.get("snapshot")
                    else None
                )
                item_id = f"{article.id}:{symbol}"
                ai_input = AIAnalysisInput(
                    item_id=item_id,
                    symbol=symbol,
                    headline=article.headline,
                    teaser=article.teaser,
                    body=article.body,
                    source_name=article.source_name,
                    novelty_score=article.novelty_score,
                    is_recap=article.is_recap,
                    snapshot=snapshot_data,
                    story_cluster_id=(
                        str(article.story_cluster_id) if article.story_cluster_id else None
                    ),
                    is_synthetic=is_syn,
                    synthetic_hint=payload.get("synthetic_catalyst_hint") if is_syn else None,
                )
                prepared.append((entry_id, payload, article, symbol, snapshot_data, ai_input))
            except Exception as exc:
                logger.exception("Stage 3 prepare error for %s: %s", entry_id, exc)
                await send_to_dlq(redis, STREAM_NEWS_ENRICHED, entry_id, payload, str(exc))
                await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)

        if not prepared:
            return 0, 0

        # Process item-by-item ONLY in chunks so a quota exhaustion after item 1 queues remaining cleanly
        generated = 0
        deferred = 0
        chunk_size = max(1, self.settings.gemini_max_batch_size)
        for i in range(0, len(prepared), chunk_size):
            chunk = prepared[i : i + chunk_size]
            ai_inputs = [p[5] for p in chunk]
            try:
                outputs = await self.catalyst_analyzer.analyze_batch(ai_inputs, redis=redis)
            except AIQuotaDeferredError as exc:
                # Queue every item in this chunk (and future chunks) — ZERO paid fallback!
                for entry_id, payload, article, symbol, _snap, ai_inp in chunk:
                    await quota.enqueue_deferred_ai_item(
                        ai_inp.item_id, payload, exc.retry_at_epoch
                    )
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)
                    deferred += 1
                continue
            except Exception as exc:
                logger.exception("Stage 3 AI batch failed: %s", exc)
                for entry_id, payload, *_rest in chunk:
                    await send_to_dlq(redis, STREAM_NEWS_ENRICHED, entry_id, payload, str(exc))
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)
                continue

            for entry_id, payload, article, symbol, snapshot_data, ai_inp in chunk:
                ai_out = outputs.get(ai_inp.item_id)
                if ai_out is None:
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)
                    continue
                try:
                    await self._persist_signal(
                        article=article,
                        symbol=symbol,
                        ticker_role=str(payload.get("ticker_role", "primary")),
                        snapshot_data=snapshot_data,
                        market_snapshot_id=payload.get("market_snapshot_id"),
                        is_syn=ai_inp.is_synthetic,
                        catalyst_ext=ai_out.extraction,
                        model_name=ai_out.model_name,
                        served_from_cache=ai_out.served_from_cache,
                        session=session,
                        redis=redis,
                    )
                    generated += 1
                except Exception as exc:
                    await session.rollback()
                    logger.exception("Stage 3 persist error for %s: %s", entry_id, exc)
                    await send_to_dlq(redis, STREAM_NEWS_ENRICHED, entry_id, payload, str(exc))
                finally:
                    await xack_event(redis, STREAM_NEWS_ENRICHED, CG_SIGNAL, entry_id)

        return generated, deferred

    async def _persist_signal(
        self,
        *,
        article: NewsArticle,
        symbol: str,
        ticker_role: str,
        snapshot_data: MarketSnapshotData | None,
        market_snapshot_id: str | None,
        is_syn: bool,
        catalyst_ext: Any,
        model_name: str,
        served_from_cache: bool,
        session: AsyncSession,
        redis: aioredis.Redis,
    ) -> None:
        catalyst_row = CatalystAnalysis(
            id=uuid.uuid4(),
            article_id=article.id,
            symbol=symbol,
            model_name=model_name,
            catalyst_type=catalyst_ext.catalyst_type,
            direction=catalyst_ext.direction,
            materiality_score=catalyst_ext.materiality_score,
            priced_in_assessment=catalyst_ext.priced_in_assessment,
            has_dilution_risk=catalyst_ext.has_dilution_risk,
            has_regulatory_risk=catalyst_ext.has_regulatory_risk,
            has_going_concern_risk=catalyst_ext.has_going_concern_risk,
            key_facts=catalyst_ext.key_facts,
            risk_factors=catalyst_ext.risk_factors,
            bullish_arguments=catalyst_ext.bullish_arguments,
            bearish_arguments=catalyst_ext.bearish_arguments,
            invalidation_conditions=catalyst_ext.invalidation_conditions,
            reasoning_summary=catalyst_ext.reasoning_summary,
            llm_confidence=catalyst_ext.llm_confidence,
            sentiment_score=catalyst_ext.sentiment_score,
            is_breaking_news=catalyst_ext.is_breaking_news,
            urgency_tier=catalyst_ext.urgency_tier,
            stock_impact_score=catalyst_ext.stock_impact_score,
            is_official_announcement=catalyst_ext.is_official_announcement,
            is_market_moving=catalyst_ext.is_market_moving,
            served_from_cache=served_from_cache,
            is_synthetic=is_syn,
        )
        session.add(catalyst_row)
        await session.flush()

        cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)
        conflict_rows = (
            await session.execute(
                select(TradingSignal, CatalystAnalysis)
                .join(CatalystAnalysis, TradingSignal.catalyst_id == CatalystAnalysis.id)
                .where(
                    TradingSignal.symbol == symbol,
                    TradingSignal.is_synthetic.is_(is_syn),
                    TradingSignal.article_id != article.id,
                    TradingSignal.created_at >= cutoff_24h,
                    or_(
                        TradingSignal.signal_type == "BEARISH",
                        CatalystAnalysis.has_dilution_risk.is_(True),
                        CatalystAnalysis.has_regulatory_risk.is_(True),
                        CatalystAnalysis.has_going_concern_risk.is_(True),
                    ),
                )
                .order_by(TradingSignal.created_at.desc())
                .limit(5)
            )
        ).all()
        conflicting_reasons: list[str] = []
        for prev_sig, prev_cat in conflict_rows:
            tags: list[str] = []
            if prev_cat.has_dilution_risk:
                tags.append("dilution")
            if prev_cat.has_regulatory_risk:
                tags.append("regulatory")
            if prev_cat.has_going_concern_risk:
                tags.append("going-concern")
            if prev_sig.signal_type == "BEARISH" and not tags:
                tags.append("bearish")
            conflicting_reasons.append(
                f"{prev_sig.signal_type} ({prev_cat.catalyst_type}: {'/'.join(tags)})"
            )

        eval_res = self.signal_engine.evaluate(
            source_credibility_score=article.source_credibility_score,
            source_name=article.source_name,
            novelty_score=article.novelty_score,
            is_recap=article.is_recap,
            catalyst=catalyst_ext,
            snapshot=snapshot_data,
            ticker_role=ticker_role,
            conflicting_bearish_reasons=conflicting_reasons or None,
        )

        snap_uuid = uuid.UUID(market_snapshot_id) if market_snapshot_id else None
        signal_row = TradingSignal(
            id=uuid.uuid4(),
            article_id=article.id,
            catalyst_id=catalyst_row.id,
            market_snapshot_id=snap_uuid,
            symbol=symbol,
            signal_type=eval_res.signal_type,
            composite_score=eval_res.composite_score,
            confidence_tier=eval_res.confidence_tier,
            risk_level=eval_res.risk_level,
            time_horizon=eval_res.time_horizon,
            credibility_score=eval_res.credibility_score,
            novelty_score=eval_res.novelty_score,
            reaction_score=eval_res.reaction_score,
            volume_score=eval_res.volume_score,
            liquidity_score=eval_res.liquidity_score,
            risk_safety_score=eval_res.risk_safety_score,
            gate_passed_all=eval_res.gate_passed_all,
            gate_audit={k: v.model_dump() for k, v in eval_res.gate_audit.items()},
            primary_reason=eval_res.primary_reason,
            advisory_only=True,
            is_synthetic=is_syn,
            data_source_label=SYNTHETIC_DATA_LABEL if is_syn else None,
        )
        session.add(signal_row)
        await session.commit()
        await session.refresh(signal_row)

        ticker_row = await session.get(Ticker, symbol)
        signal_out = TradingSignalOut(
            id=str(signal_row.id),
            article_id=str(article.id),
            catalyst_id=str(catalyst_row.id),
            market_snapshot_id=str(snap_uuid) if snap_uuid else None,
            symbol=symbol,
            company_name=ticker_row.company_name if ticker_row else None,
            headline=article.headline,
            source_name=article.source_name,
            source_url=article.url,
            ai_provider_model=model_name,
            signal_type=eval_res.signal_type,
            composite_score=eval_res.composite_score,
            confidence_tier=eval_res.confidence_tier,
            risk_level=eval_res.risk_level,
            time_horizon=eval_res.time_horizon,
            catalyst_type=catalyst_ext.catalyst_type,
            catalyst_direction=catalyst_ext.direction,
            priced_in_assessment=catalyst_ext.priced_in_assessment,
            materiality_score=catalyst_ext.materiality_score,
            sentiment_score=catalyst_ext.sentiment_score,
            is_breaking_news=catalyst_ext.is_breaking_news,
            urgency_tier=catalyst_ext.urgency_tier,
            stock_impact_score=catalyst_ext.stock_impact_score,
            is_official_announcement=catalyst_ext.is_official_announcement,
            is_market_moving=catalyst_ext.is_market_moving,
            credibility_score=eval_res.credibility_score,
            novelty_score=eval_res.novelty_score,
            reaction_score=eval_res.reaction_score,
            volume_score=eval_res.volume_score,
            liquidity_score=eval_res.liquidity_score,
            risk_safety_score=eval_res.risk_safety_score,
            gate_passed_all=eval_res.gate_passed_all,
            gate_audit=eval_res.gate_audit,
            primary_reason=eval_res.primary_reason,
            reasoning_summary=catalyst_ext.reasoning_summary,
            key_facts=catalyst_ext.key_facts,
            risk_factors=catalyst_ext.risk_factors,
            bullish_arguments=catalyst_ext.bullish_arguments,
            bearish_arguments=catalyst_ext.bearish_arguments,
            invalidation_conditions=catalyst_ext.invalidation_conditions,
            has_dilution_risk=catalyst_ext.has_dilution_risk,
            has_regulatory_risk=catalyst_ext.has_regulatory_risk,
            has_going_concern_risk=catalyst_ext.has_going_concern_risk,
            last_price=snapshot_data.last_price if snapshot_data else None,
            day_change_pct=snapshot_data.day_change_pct if snapshot_data else None,
            price_move_5m_pct=snapshot_data.price_move_5m_pct if snapshot_data else None,
            price_move_30m_pct=snapshot_data.price_move_30m_pct if snapshot_data else None,
            pre_news_price=snapshot_data.pre_news_price if snapshot_data else None,
            post_news_price_change_pct=(
                snapshot_data.post_news_price_change_pct if snapshot_data else None
            ),
            pre_news_volume_5m=snapshot_data.pre_news_volume_5m if snapshot_data else None,
            post_news_volume_5m=snapshot_data.post_news_volume_5m if snapshot_data else None,
            post_news_volume_ratio=(
                snapshot_data.post_news_volume_ratio if snapshot_data else None
            ),
            rvol=snapshot_data.rvol if snapshot_data else None,
            bid_ask_spread_pct=snapshot_data.bid_ask_spread_pct if snapshot_data else None,
            avg_daily_dollar_volume_20d=(
                snapshot_data.avg_daily_dollar_volume_20d if snapshot_data else None
            ),
            market_session=snapshot_data.market_session if snapshot_data else None,
            market_data_provider=snapshot_data.provider if snapshot_data else None,
            data_freshness=snapshot_data.data_freshness if snapshot_data else "unavailable",
            delay_minutes=snapshot_data.delay_minutes if snapshot_data else 0,
            served_from_cache=snapshot_data.served_from_cache if snapshot_data else False,
            cache_age_seconds=snapshot_data.cache_age_seconds if snapshot_data else 0,
            advisory_only=True,
            is_synthetic=is_syn,
            data_source_label=SYNTHETIC_DATA_LABEL if is_syn else None,
            created_at=signal_row.created_at,
        )
        await publish_realtime_event(
            redis, "signal.created", signal_out.model_dump(mode="json")
        )
        await xadd_event(
            redis,
            STREAM_SIGNALS_GENERATED,
            {
                "signal_id": str(signal_row.id),
                "headline": article.headline,
                "is_synthetic": is_syn,
            },
        )

    async def _process_signal_notify(
        self,
        payload: dict[str, Any],
        session: AsyncSession,
        redis: aioredis.Redis,
    ) -> None:
        signal_id = uuid.UUID(payload["signal_id"])
        signal = await session.get(TradingSignal, signal_id)
        if signal is None:
            return
        headline = str(payload.get("headline", ""))
        await self.push_dispatcher.dispatch_signal(
            signal=signal,
            headline=headline,
            session=session,
            redis=redis,
        )
        try:
            await self.discord_dispatcher.dispatch_signal(
                signal=signal,
                headline=headline,
                session=session,
                redis=redis,
            )
        except Exception as exc:
            logger.warning("Discord dispatch error for signal %s: %s", signal.id, exc)


def _dec(value: float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(round(value, 4)))
