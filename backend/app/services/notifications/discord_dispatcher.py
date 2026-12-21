from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.market import MarketSnapshot
from app.models.signal import TradingSignal
from app.schemas.news import SYNTHETIC_DATA_LABEL

logger = logging.getLogger(__name__)

REDIS_DISCORD_CONFIG = "discord:config"
REDIS_DISCORD_HISTORY = "discord:history"
REDIS_DISCORD_RATELIMIT = "discord:ratelimit:until"
QUEUE_DISCORD_RETRY = "queue:discord:retry"
QUEUE_DISCORD_RETRY_PAYLOAD = "queue:discord:retry:payload:"

_DISCORD_WEBHOOK_RE = re.compile(
    r"^https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/(\d+)/([A-Za-z0-9_\-]+)$"
)

_VERDICT_COLORS: dict[str, int] = {
    "BUY": 0x16A34A,
    "BEARISH": 0xDC2626,
    "WATCH": 0xD97706,
    "AVOID": 0x64748B,
}

_RETRY_BACKOFFS = (5.0, 20.0, 60.0)


def validate_discord_webhook_url(url: str | None) -> str | None:
    """Strictly validate Discord webhook URLs to prevent SSRF to arbitrary hosts."""
    if not url or not url.strip():
        return None
    cleaned = url.strip()
    if not _DISCORD_WEBHOOK_RE.match(cleaned):
        return None
    return cleaned


def mask_discord_webhook(url: str | None) -> str | None:
    """Return a safe masked representation of a Discord webhook URL."""
    if not url:
        return None
    match = _DISCORD_WEBHOOK_RE.match(url.strip())
    if not match:
        return "***redacted***"
    webhook_id = match.group(1)
    return f"https://discord.com/api/webhooks/{webhook_id}/***redacted***"


def _scrub_webhook_token(text: str, webhook_url: str | None) -> str:
    if not text or not webhook_url:
        return text
    out = text.replace(webhook_url, mask_discord_webhook(webhook_url) or "***redacted***")
    match = _DISCORD_WEBHOOK_RE.match(webhook_url.strip())
    if match:
        out = out.replace(match.group(2), "***redacted***")
    return out


@dataclass
class EffectiveDiscordConfig:
    webhook_url: str | None
    enabled: bool
    signal_types: list[str]
    alert_tickers: list[str]
    min_signal_score: float
    include_synthetic: bool
    cooldown_seconds: int


def _parse_json_list(raw: Any, default: list[str]) -> list[str]:
    if not raw:
        return list(default)
    if isinstance(raw, list):
        return [str(x).upper().strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list):
                return [str(x).upper().strip() for x in loaded if str(x).strip()]
        except json.JSONDecodeError:
            return [x.upper().strip() for x in raw.split(",") if x.strip()]
    return list(default)


def _parse_bool(raw: Any, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


class DiscordDispatcher:
    """Phase 2 Discord webhook alert dispatcher with filtering, cooldown, rate-limit & retry queue."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    async def load_config(self, redis: aioredis.Redis) -> EffectiveDiscordConfig:
        raw = await redis.hgetall(REDIS_DISCORD_CONFIG)
        raw_url = raw.get("webhook_url") or self.settings.clean_discord_webhook_url
        validated_url = validate_discord_webhook_url(raw_url)
        enabled = _parse_bool(raw.get("enabled"), self.settings.discord_enabled)
        signal_types = _parse_json_list(
            raw.get("signal_types"), list(self.settings.discord_signal_types)
        )
        alert_tickers = _parse_json_list(
            raw.get("alert_tickers"), list(self.settings.discord_alert_tickers)
        )
        try:
            min_score = (
                float(raw["min_signal_score"])
                if raw.get("min_signal_score") is not None and raw.get("min_signal_score") != ""
                else float(self.settings.discord_min_signal_score)
            )
        except (TypeError, ValueError):
            min_score = float(self.settings.discord_min_signal_score)
        include_synthetic = _parse_bool(
            raw.get("include_synthetic"), self.settings.discord_include_synthetic
        )
        try:
            cooldown_s = (
                int(raw["cooldown_seconds"])
                if raw.get("cooldown_seconds") is not None and raw.get("cooldown_seconds") != ""
                else int(self.settings.discord_cooldown_seconds)
            )
        except (TypeError, ValueError):
            cooldown_s = int(self.settings.discord_cooldown_seconds)
        return EffectiveDiscordConfig(
            webhook_url=validated_url,
            enabled=enabled,
            signal_types=signal_types,
            alert_tickers=sorted(set(alert_tickers)),
            min_signal_score=max(0.0, min(100.0, min_score)),
            include_synthetic=include_synthetic,
            cooldown_seconds=max(0, cooldown_s),
        )

    async def save_config(
        self,
        redis: aioredis.Redis,
        *,
        webhook_url: str | None = None,
        clear_webhook: bool = False,
        enabled: bool | None = None,
        signal_types: list[str] | None = None,
        alert_tickers: list[str] | None = None,
        min_signal_score: float | None = None,
        include_synthetic: bool | None = None,
        cooldown_seconds: int | None = None,
    ) -> EffectiveDiscordConfig:
        mapping: dict[str, str] = {}
        if clear_webhook:
            await redis.hdel(REDIS_DISCORD_CONFIG, "webhook_url")
        elif webhook_url is not None and webhook_url.strip():
            valid = validate_discord_webhook_url(webhook_url)
            if valid is None:
                raise ValueError(
                    "Invalid Discord webhook URL. Must match https://discord.com/api/webhooks/<id>/<token>."
                )
            mapping["webhook_url"] = valid
        if enabled is not None:
            mapping["enabled"] = "1" if enabled else "0"
        if signal_types is not None:
            mapping["signal_types"] = json.dumps(
                [s.upper().strip() for s in signal_types if s and s.strip()]
            )
        if alert_tickers is not None:
            mapping["alert_tickers"] = json.dumps(
                sorted({t.upper().strip() for t in alert_tickers if t and t.strip()})[:50]
            )
        if min_signal_score is not None:
            mapping["min_signal_score"] = str(max(0.0, min(100.0, float(min_signal_score))))
        if include_synthetic is not None:
            mapping["include_synthetic"] = "1" if include_synthetic else "0"
        if cooldown_seconds is not None:
            mapping["cooldown_seconds"] = str(max(0, int(cooldown_seconds)))
        if mapping:
            await redis.hset(REDIS_DISCORD_CONFIG, mapping=mapping)
        return await self.load_config(redis)

    async def is_configured(self, redis: aioredis.Redis) -> bool:
        cfg = await self.load_config(redis)
        return bool(cfg.webhook_url)

    async def get_retry_queue_depth(self, redis: aioredis.Redis) -> int:
        return int(await redis.zcard(QUEUE_DISCORD_RETRY))

    async def get_history(self, redis: aioredis.Redis, limit: int = 20) -> list[dict[str, Any]]:
        rows = await redis.lrange(REDIS_DISCORD_HISTORY, 0, max(0, limit - 1))
        out: list[dict[str, Any]] = []
        for raw in rows:
            try:
                out.append(json.loads(raw))
            except Exception:
                continue
        return out

    async def _record_history(
        self,
        redis: aioredis.Redis,
        *,
        signal_id: str | None,
        symbol: str,
        signal_type: str,
        status: str,
        error: str | None = None,
        webhook_url: str | None = None,
    ) -> None:
        entry = {
            "id": str(uuid.uuid4()),
            "signal_id": signal_id,
            "symbol": symbol,
            "signal_type": signal_type,
            "status": status,
            "error": _scrub_webhook_token(error, webhook_url)[:240] if error else None,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        await redis.lpush(REDIS_DISCORD_HISTORY, json.dumps(entry))
        await redis.ltrim(REDIS_DISCORD_HISTORY, 0, 49)

    async def _enqueue_retry(
        self,
        redis: aioredis.Redis,
        *,
        job_id: str,
        job_payload: dict[str, Any],
        run_at_epoch: float,
    ) -> None:
        await redis.set(
            f"{QUEUE_DISCORD_RETRY_PAYLOAD}{job_id}",
            json.dumps(job_payload),
            ex=86_400,
        )
        await redis.zadd(QUEUE_DISCORD_RETRY, {job_id: run_at_epoch})

    def _build_signal_embed(
        self,
        signal: TradingSignal,
        headline: str,
        snapshot: MarketSnapshot | None,
    ) -> dict[str, Any]:
        prefix = f"{SYNTHETIC_DATA_LABEL} " if signal.is_synthetic else ""
        color = _VERDICT_COLORS.get(signal.signal_type, 0x3B82F6)
        price_str = (
            f"${float(snapshot.last_price):.2f}"
            if snapshot is not None and snapshot.last_price is not None
            else "n/a"
        )
        rvol_str = (
            f"{snapshot.rvol:.2f}x"
            if snapshot is not None and snapshot.rvol is not None
            else "n/a"
        )
        freshness_str = (
            f"{snapshot.data_freshness} ({snapshot.delay_minutes}m delay)"
            if snapshot is not None and snapshot.delay_minutes > 0
            else (snapshot.data_freshness if snapshot is not None else "unavailable")
        )
        return {
            "username": "NEWSEDGE AI",
            "embeds": [
                {
                    "title": f"{prefix}{signal.signal_type} • ${signal.symbol} ({signal.composite_score:.1f}/100)",
                    "description": f"**{headline[:220]}**\n\n{signal.primary_reason[:500]}",
                    "color": color,
                    "fields": [
                        {"name": "Risk Level", "value": signal.risk_level, "inline": True},
                        {
                            "name": "Horizon",
                            "value": signal.time_horizon.replace("_", " "),
                            "inline": True,
                        },
                        {"name": "Price / RVOL", "value": f"{price_str} / {rvol_str}", "inline": True},
                        {"name": "Data Freshness", "value": freshness_str, "inline": True},
                    ],
                    "footer": {
                        "text": "Advisory Only — NEWSEDGE AI never executes trades"
                    },
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ],
        }

    async def _post_payload(
        self,
        redis: aioredis.Redis,
        *,
        webhook_url: str,
        discord_body: dict[str, Any],
        signal_id: str | None,
        symbol: str,
        signal_type: str,
        cooldown_key: str | None,
        cooldown_seconds: int,
        attempt: int = 0,
    ) -> dict[str, Any]:
        now_ts = time.time()
        rl_raw = await redis.get(REDIS_DISCORD_RATELIMIT)
        if rl_raw:
            try:
                rl_until = float(rl_raw)
                if rl_until > now_ts:
                    job_id = str(uuid.uuid4())
                    await self._enqueue_retry(
                        redis,
                        job_id=job_id,
                        job_payload={
                            "webhook_url": webhook_url,
                            "discord_body": discord_body,
                            "signal_id": signal_id,
                            "symbol": symbol,
                            "signal_type": signal_type,
                            "cooldown_key": cooldown_key,
                            "cooldown_seconds": cooldown_seconds,
                            "attempt": attempt,
                        },
                        run_at_epoch=rl_until,
                    )
                    await self._record_history(
                        redis,
                        signal_id=signal_id,
                        symbol=symbol,
                        signal_type=signal_type,
                        status="queued_rate_limit",
                        webhook_url=webhook_url,
                    )
                    return {"status": "queued_rate_limit", "retry_at": rl_until}
            except (TypeError, ValueError):
                pass

        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self.transport) as client:
                resp = await client.post(webhook_url, json=discord_body)
        except httpx.TransportError as exc:
            safe_err = _scrub_webhook_token(str(exc), webhook_url)
            if attempt < len(_RETRY_BACKOFFS):
                retry_at = time.time() + _RETRY_BACKOFFS[attempt]
                job_id = str(uuid.uuid4())
                await self._enqueue_retry(
                    redis,
                    job_id=job_id,
                    job_payload={
                        "webhook_url": webhook_url,
                        "discord_body": discord_body,
                        "signal_id": signal_id,
                        "symbol": symbol,
                        "signal_type": signal_type,
                        "cooldown_key": cooldown_key,
                        "cooldown_seconds": cooldown_seconds,
                        "attempt": attempt + 1,
                    },
                    run_at_epoch=retry_at,
                )
                await self._record_history(
                    redis,
                    signal_id=signal_id,
                    symbol=symbol,
                    signal_type=signal_type,
                    status="queued_retry",
                    error=safe_err,
                    webhook_url=webhook_url,
                )
                return {"status": "queued_retry", "retry_at": retry_at, "error": safe_err}
            await self._record_history(
                redis,
                signal_id=signal_id,
                symbol=symbol,
                signal_type=signal_type,
                status="failed",
                error=safe_err,
                webhook_url=webhook_url,
            )
            return {"status": "failed", "error": safe_err}

        if resp.status_code in (200, 204):
            if cooldown_key and cooldown_seconds > 0:
                await redis.set(cooldown_key, "1", ex=cooldown_seconds)
            await self._record_history(
                redis,
                signal_id=signal_id,
                symbol=symbol,
                signal_type=signal_type,
                status="sent",
                webhook_url=webhook_url,
            )
            return {"status": "sent", "http_status": resp.status_code}

        if resp.status_code == 429:
            retry_after = 5.0
            try:
                body_json = resp.json()
                if isinstance(body_json, dict) and body_json.get("retry_after") is not None:
                    retry_after = max(0.5, float(body_json["retry_after"]))
            except Exception:
                hdr = resp.headers.get("Retry-After")
                if hdr:
                    try:
                        retry_after = max(0.5, float(hdr))
                    except ValueError:
                        pass
            rl_until = time.time() + retry_after
            await redis.set(
                REDIS_DISCORD_RATELIMIT, str(rl_until), ex=max(5, int(retry_after) + 5)
            )
            job_id = str(uuid.uuid4())
            await self._enqueue_retry(
                redis,
                job_id=job_id,
                job_payload={
                    "webhook_url": webhook_url,
                    "discord_body": discord_body,
                    "signal_id": signal_id,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "cooldown_key": cooldown_key,
                    "cooldown_seconds": cooldown_seconds,
                    "attempt": attempt,
                },
                run_at_epoch=rl_until,
            )
            await self._record_history(
                redis,
                signal_id=signal_id,
                symbol=symbol,
                signal_type=signal_type,
                status="queued_rate_limit",
                error=f"HTTP 429 (retry_after={retry_after:.1f}s)",
                webhook_url=webhook_url,
            )
            return {"status": "queued_rate_limit", "retry_at": rl_until}

        safe_err = _scrub_webhook_token(f"HTTP {resp.status_code}: {resp.text[:180]}", webhook_url)
        if resp.status_code >= 500 and attempt < len(_RETRY_BACKOFFS):
            retry_at = time.time() + _RETRY_BACKOFFS[attempt]
            job_id = str(uuid.uuid4())
            await self._enqueue_retry(
                redis,
                job_id=job_id,
                job_payload={
                    "webhook_url": webhook_url,
                    "discord_body": discord_body,
                    "signal_id": signal_id,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "cooldown_key": cooldown_key,
                    "cooldown_seconds": cooldown_seconds,
                    "attempt": attempt + 1,
                },
                run_at_epoch=retry_at,
            )
            await self._record_history(
                redis,
                signal_id=signal_id,
                symbol=symbol,
                signal_type=signal_type,
                status="queued_retry",
                error=safe_err,
                webhook_url=webhook_url,
            )
            return {"status": "queued_retry", "retry_at": retry_at, "error": safe_err}

        await self._record_history(
            redis,
            signal_id=signal_id,
            symbol=symbol,
            signal_type=signal_type,
            status="failed",
            error=safe_err,
            webhook_url=webhook_url,
        )
        return {"status": "failed", "http_status": resp.status_code, "error": safe_err}

    async def dispatch_signal(
        self,
        *,
        signal: TradingSignal,
        headline: str,
        session: AsyncSession,
        redis: aioredis.Redis,
    ) -> dict[str, Any]:
        cfg = await self.load_config(redis)
        if not cfg.enabled or not cfg.webhook_url:
            return {"status": "skipped_unconfigured"}
        if signal.is_synthetic and not cfg.include_synthetic:
            return {"status": "skipped_synthetic"}
        if signal.signal_type not in cfg.signal_types:
            return {"status": "skipped_verdict"}
        if signal.composite_score < cfg.min_signal_score:
            return {"status": "skipped_score"}
        if cfg.alert_tickers and signal.symbol.upper() not in cfg.alert_tickers:
            return {"status": "skipped_ticker"}

        cooldown_key = f"discord:cooldown:{signal.symbol}:{signal.signal_type}"
        if cfg.cooldown_seconds > 0 and await redis.exists(cooldown_key):
            await self._record_history(
                redis,
                signal_id=str(signal.id),
                symbol=signal.symbol,
                signal_type=signal.signal_type,
                status="suppressed_cooldown",
                webhook_url=cfg.webhook_url,
            )
            return {"status": "suppressed_cooldown"}

        snapshot: MarketSnapshot | None = None
        if signal.market_snapshot_id is not None:
            snapshot = await session.get(MarketSnapshot, signal.market_snapshot_id)

        discord_body = self._build_signal_embed(signal, headline, snapshot)
        return await self._post_payload(
            redis,
            webhook_url=cfg.webhook_url,
            discord_body=discord_body,
            signal_id=str(signal.id),
            symbol=signal.symbol,
            signal_type=signal.signal_type,
            cooldown_key=cooldown_key,
            cooldown_seconds=cfg.cooldown_seconds,
            attempt=0,
        )

    async def drain_retry_queue(self, redis: aioredis.Redis, limit: int = 20) -> int:
        now_ts = time.time()
        rl_raw = await redis.get(REDIS_DISCORD_RATELIMIT)
        if rl_raw:
            try:
                if float(rl_raw) > now_ts:
                    return 0
            except (TypeError, ValueError):
                pass

        due_ids = await redis.zrangebyscore(QUEUE_DISCORD_RETRY, min="-inf", max=now_ts, start=0, num=limit)
        if not due_ids:
            return 0

        processed = 0
        for job_id in due_ids:
            await redis.zrem(QUEUE_DISCORD_RETRY, job_id)
            p_key = f"{QUEUE_DISCORD_RETRY_PAYLOAD}{job_id}"
            raw_payload = await redis.get(p_key)
            await redis.delete(p_key)
            if not raw_payload:
                continue
            try:
                job = json.loads(raw_payload)
            except json.JSONDecodeError:
                continue
            await self._post_payload(
                redis,
                webhook_url=str(job["webhook_url"]),
                discord_body=job["discord_body"],
                signal_id=job.get("signal_id"),
                symbol=str(job.get("symbol", "N/A")),
                signal_type=str(job.get("signal_type", "TEST")),
                cooldown_key=job.get("cooldown_key"),
                cooldown_seconds=int(job.get("cooldown_seconds", 0)),
                attempt=int(job.get("attempt", 0)),
            )
            processed += 1
        return processed

    async def send_test_webhook(self, redis: aioredis.Redis) -> dict[str, Any]:
        cfg = await self.load_config(redis)
        if not cfg.webhook_url:
            return {
                "status": "not_configured",
                "detail": "No Discord webhook URL configured yet.",
            }
        body = {
            "username": "NEWSEDGE AI",
            "embeds": [
                {
                    "title": "[TEST WEBHOOK] NEWSEDGE AI Discord Integration",
                    "description": (
                        "Discord signal alerts are active and passing webhook validation.\n"
                        f"Verdicts: {', '.join(cfg.signal_types) or 'None'} • "
                        f"Min Score: {cfg.min_signal_score:.0f}+ • "
                        f"Tickers: {', '.join(cfg.alert_tickers) if cfg.alert_tickers else 'ALL'}"
                    ),
                    "color": 0x0A84FF,
                    "footer": {"text": "Advisory Only — NEWSEDGE AI never executes trades"},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ],
        }
        return await self._post_payload(
            redis,
            webhook_url=cfg.webhook_url,
            discord_body=body,
            signal_id=None,
            symbol="TEST",
            signal_type="TEST",
            cooldown_key=None,
            cooldown_seconds=0,
            attempt=0,
        )
