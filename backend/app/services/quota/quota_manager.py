from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import redis.asyncio as aioredis

from app.core.config import scrub_secrets

_PT = ZoneInfo("America/Los_Angeles")
QUEUE_AI_DEFERRED = "queue:ai:deferred"


def next_midnight_pacific_epoch(now_utc: datetime | None = None) -> float:
    """Google AI Studio Free Tier RPD quotas reset at midnight Pacific Time."""
    ref = (now_utc or datetime.now(timezone.utc)).astimezone(_PT)
    next_day = (ref + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
    return next_day.timestamp()


def current_pt_day_key(now_utc: datetime | None = None) -> str:
    return (now_utc or datetime.now(timezone.utc)).astimezone(_PT).strftime("%Y-%m-%d")


def next_minute_epoch(now_utc: datetime | None = None) -> float:
    now_ts = (now_utc or datetime.now(timezone.utc)).timestamp()
    return float((int(now_ts // 60) + 1) * 60 + 2)


@dataclass
class QuotaDecision:
    allowed: bool
    reason: str
    retry_at_epoch: float = 0.0
    rpm_used: int = 0
    rpm_limit: int = 0
    tpm_used: int = 0
    tpm_limit: int = 0
    rpd_used: int = 0
    rpd_limit: int = 0


_RESERVE_QUOTA_LUA = """
local rpm_key = KEYS[1]
local tpm_key = KEYS[2]
local rpd_key = KEYS[3]
local stats_key = KEYS[4]

local rpm_limit = tonumber(ARGV[1])
local tpm_limit = tonumber(ARGV[2])
local rpd_limit = tonumber(ARGV[3])
local est_tokens = tonumber(ARGV[4])
local now_ts = tonumber(ARGV[5])
local next_min_ts = tonumber(ARGV[6])
local next_mid_ts = tonumber(ARGV[7])

local rpm_used = tonumber(redis.call('GET', rpm_key) or '0')
local tpm_used = tonumber(redis.call('GET', tpm_key) or '0')
local rpd_used = tonumber(redis.call('GET', rpd_key) or '0')

local cooldown_raw = redis.call('HGET', stats_key, 'cooldown_until')
if cooldown_raw then
    local cooldown_until = tonumber(cooldown_raw)
    if cooldown_until and cooldown_until > now_ts then
        local st = redis.call('HGET', stats_key, 'rate_limit_status') or 'cooldown'
        return {0, st, cooldown_raw, rpm_used, tpm_used, rpd_used}
    end
end

if rpd_used >= rpd_limit then
    redis.call('HSET', stats_key, 'rate_limit_status', 'rpd_exhausted', 'cooldown_until', tostring(next_mid_ts))
    redis.call('EXPIRE', stats_key, 172800)
    return {0, 'rpd_exhausted', tostring(next_mid_ts), rpm_used, tpm_used, rpd_used}
end

if rpm_used >= rpm_limit or (tpm_used + est_tokens) > tpm_limit then
    local reason = (rpm_used >= rpm_limit) and 'rpm_throttled' or 'tpm_throttled'
    redis.call('HSET', stats_key, 'rate_limit_status', reason)
    redis.call('EXPIRE', stats_key, 172800)
    return {0, reason, tostring(next_min_ts), rpm_used, tpm_used, rpd_used}
end

local new_rpm = redis.call('INCR', rpm_key)
redis.call('EXPIRE', rpm_key, 120)
local new_tpm = redis.call('INCRBY', tpm_key, math.max(0, est_tokens))
redis.call('EXPIRE', tpm_key, 120)
local new_rpd = redis.call('INCR', rpd_key)
redis.call('EXPIRE', rpd_key, 172800)
redis.call('HSET', stats_key, 'rate_limit_status', 'ok')
redis.call('EXPIRE', stats_key, 172800)

return {1, 'ok', '0', new_rpm, new_tpm, new_rpd}
"""


class QuotaManager:
    """Redis-backed free-tier quota guard, usage monitor, and deferred AI retry queue."""

    def __init__(self, redis: aioredis.Redis) -> None:
        self.redis = redis

    async def check_and_reserve(
        self,
        *,
        provider: str,
        rpm_limit: int,
        tpm_limit: int,
        rpd_limit: int,
        estimated_tokens: int = 800,
        now_utc: datetime | None = None,
    ) -> QuotaDecision:
        ref = now_utc or datetime.now(timezone.utc)
        now_ts = ref.timestamp()
        day = current_pt_day_key(ref)
        minute = int(now_ts // 60)

        rpm_key = f"quota:{provider}:rpm:{minute}"
        tpm_key = f"quota:{provider}:tpm:{minute}"
        rpd_key = f"quota:{provider}:rpd:{day}"
        stats_key = f"quota:{provider}:stats:{day}"

        res = await self.redis.eval(  # type: ignore[misc]
            _RESERVE_QUOTA_LUA,
            4,
            rpm_key,
            tpm_key,
            rpd_key,
            stats_key,
            int(rpm_limit),
            int(tpm_limit),
            int(rpd_limit),
            max(0, int(estimated_tokens)),
            f"{now_ts:.6f}",
            f"{next_minute_epoch(ref):.6f}",
            f"{next_midnight_pacific_epoch(ref):.6f}",
        )
        allowed = bool(int(res[0]))
        reason = str(res[1])
        retry_at = float(res[2]) if not allowed else 0.0
        rpm_used = int(res[3])
        tpm_used = int(res[4])
        rpd_used = int(res[5])

        return QuotaDecision(
            allowed=allowed,
            reason=reason,
            retry_at_epoch=retry_at,
            rpm_used=rpm_used,
            rpm_limit=rpm_limit,
            tpm_used=tpm_used,
            tpm_limit=tpm_limit,
            rpd_used=rpd_used,
            rpd_limit=rpd_limit,
        )

    async def record_success(
        self,
        provider: str,
        *,
        tokens_used: int = 0,
        items_count: int = 1,
        now_utc: datetime | None = None,
    ) -> None:
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        stats_key = f"quota:{provider}:stats:{day}"
        await self.redis.hincrby(stats_key, "requests_ok", 1)
        if items_count > 1:
            await self.redis.hincrby(stats_key, "batched_items", items_count - 1)
        if tokens_used > 0:
            await self.redis.hincrby(stats_key, "tokens_used", tokens_used)
        await self.redis.hset(
            stats_key,
            mapping={
                "last_success_at": ref.isoformat(),
                "rate_limit_status": "ok",
                "last_error": "",
            },
        )
        await self.redis.expire(stats_key, 172_800)

    async def record_cache_hit(self, provider: str, now_utc: datetime | None = None) -> None:
        day = current_pt_day_key(now_utc)
        stats_key = f"quota:{provider}:stats:{day}"
        await self.redis.hincrby(stats_key, "cache_hits", 1)
        await self.redis.expire(stats_key, 172_800)

    async def record_deterministic_bypass(
        self, provider: str, now_utc: datetime | None = None
    ) -> None:
        day = current_pt_day_key(now_utc)
        stats_key = f"quota:{provider}:stats:{day}"
        await self.redis.hincrby(stats_key, "deterministic_bypasses", 1)
        await self.redis.expire(stats_key, 172_800)

    async def record_provider_event(
        self,
        provider: str,
        *,
        ok: bool,
        items_fetched: int = 0,
        error: str | None = None,
        now_utc: datetime | None = None,
    ) -> None:
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        stats_key = f"quota:{provider}:stats:{day}"
        if ok:
            await self.redis.hincrby(stats_key, "requests_ok", 1)
            if items_fetched > 0:
                await self.redis.hincrby(stats_key, "items_fetched", items_fetched)
            await self.redis.hset(
                stats_key,
                mapping={
                    "last_success_at": ref.isoformat(),
                    "rate_limit_status": "ok",
                    "last_error": "",
                },
            )
        else:
            safe_error = scrub_secrets(error or "unknown")[:240]
            await self.redis.hincrby(stats_key, "requests_err", 1)
            await self.redis.hset(
                stats_key,
                mapping={
                    "last_error": safe_error,
                    "rate_limit_status": "error",
                },
            )
        await self.redis.expire(stats_key, 172_800)

    async def record_upstream_429(
        self,
        provider: str,
        *,
        is_daily_exhausted: bool = False,
        error: str = "429 RESOURCE_EXHAUSTED",
        now_utc: datetime | None = None,
    ) -> float:
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        stats_key = f"quota:{provider}:stats:{day}"
        retry_at = (
            next_midnight_pacific_epoch(ref)
            if is_daily_exhausted
            else next_minute_epoch(ref)
        )
        status = "rpd_exhausted" if is_daily_exhausted else "rpm_throttled"
        safe_error = scrub_secrets(error)[:240]
        await self.redis.hincrby(stats_key, "requests_429", 1)
        await self.redis.hset(
            stats_key,
            mapping={
                "rate_limit_status": status,
                "cooldown_until": str(retry_at),
                "last_error": safe_error,
            },
        )
        await self.redis.expire(stats_key, 172_800)
        return retry_at

    async def record_auth_error(
        self,
        provider: str,
        *,
        error: str = "API_KEY_INVALID",
        cooldown_seconds: int = 300,
        now_utc: datetime | None = None,
    ) -> float:
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        stats_key = f"quota:{provider}:stats:{day}"
        retry_at = ref.timestamp() + max(60, int(cooldown_seconds))
        safe_error = scrub_secrets(error)[:240]
        await self.redis.hincrby(stats_key, "requests_err", 1)
        await self.redis.hset(
            stats_key,
            mapping={
                "rate_limit_status": "auth_error",
                "cooldown_until": str(retry_at),
                "last_error": safe_error,
            },
        )
        await self.redis.expire(stats_key, 172_800)
        return retry_at

    async def reset_provider_quota_for_window(
        self, provider: str, now_utc: datetime | None = None
    ) -> None:
        """Clear cooldown and counters (used by tests verifying recovery after reset)."""
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        minute = int(ref.timestamp() // 60)
        await self.redis.delete(
            f"quota:{provider}:rpm:{minute}",
            f"quota:{provider}:tpm:{minute}",
            f"quota:{provider}:rpd:{day}",
        )
        stats_key = f"quota:{provider}:stats:{day}"
        await self.redis.hdel(stats_key, "cooldown_until")
        await self.redis.hset(stats_key, "rate_limit_status", "ok")

    async def enqueue_deferred_ai_item(
        self,
        dedup_id: str,
        payload: dict[str, Any],
        retry_at_epoch: float,
    ) -> None:
        """Queue an item in Redis Sorted Set to retry automatically when quota resets."""
        meta_key = f"{QUEUE_AI_DEFERRED}:payload:{dedup_id}"
        await self.redis.set(meta_key, json.dumps(payload, default=str), ex=259_200)
        await self.redis.zadd(QUEUE_AI_DEFERRED, {dedup_id: float(retry_at_epoch)})

    async def pop_ready_deferred_ai_items(
        self,
        now_epoch: float | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        cutoff = time.time() if now_epoch is None else now_epoch
        ids = await self.redis.zrangebyscore(QUEUE_AI_DEFERRED, min="-inf", max=cutoff, start=0, num=limit)
        if not ids:
            return []
        items: list[dict[str, Any]] = []
        for raw_id in ids:
            dedup_id = str(raw_id)
            meta_key = f"{QUEUE_AI_DEFERRED}:payload:{dedup_id}"
            raw_payload = await self.redis.get(meta_key)
            await self.redis.zrem(QUEUE_AI_DEFERRED, dedup_id)
            await self.redis.delete(meta_key)
            if raw_payload:
                try:
                    items.append(json.loads(raw_payload))
                except json.JSONDecodeError:
                    continue
        return items

    async def get_deferred_queue_depth(self) -> int:
        return int(await self.redis.zcard(QUEUE_AI_DEFERRED) or 0)

    async def get_provider_metrics(
        self,
        provider: str,
        *,
        rpm_limit: int | None = None,
        tpm_limit: int | None = None,
        rpd_limit: int | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, Any]:
        ref = now_utc or datetime.now(timezone.utc)
        day = current_pt_day_key(ref)
        minute = int(ref.timestamp() // 60)

        stats = await self.redis.hgetall(f"quota:{provider}:stats:{day}")
        rpm_used = int(await self.redis.get(f"quota:{provider}:rpm:{minute}") or 0)
        tpm_used = int(await self.redis.get(f"quota:{provider}:tpm:{minute}") or 0)
        rpd_used = int(await self.redis.get(f"quota:{provider}:rpd:{day}") or 0)

        rpd_remaining = max(0, rpd_limit - rpd_used) if rpd_limit is not None else None
        rpm_remaining = max(0, rpm_limit - rpm_used) if rpm_limit is not None else None

        cooldown_raw = stats.get("cooldown_until")
        cooldown_until_iso: str | None = None
        if cooldown_raw:
            try:
                ts = float(cooldown_raw)
                if ts > ref.timestamp():
                    cooldown_until_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except (TypeError, ValueError):
                pass

        return {
            "provider": provider,
            "requests_ok": int(stats.get("requests_ok", 0)),
            "requests_429": int(stats.get("requests_429", 0)),
            "requests_err": int(stats.get("requests_err", 0)),
            "items_fetched": int(stats.get("items_fetched", 0)),
            "tokens_used": int(stats.get("tokens_used", 0)),
            "cache_hits": int(stats.get("cache_hits", 0)),
            "batched_items": int(stats.get("batched_items", 0)),
            "deterministic_bypasses": int(stats.get("deterministic_bypasses", 0)),
            "rpm_used": rpm_used,
            "rpm_limit": rpm_limit,
            "rpm_remaining": rpm_remaining,
            "tpm_used": tpm_used,
            "tpm_limit": tpm_limit,
            "rpd_used": rpd_used,
            "rpd_limit": rpd_limit,
            "rpd_remaining": rpd_remaining,
            "quota_resets_at": datetime.fromtimestamp(
                next_midnight_pacific_epoch(ref), tz=timezone.utc
            ).isoformat(),
            "rate_limit_status": stats.get("rate_limit_status", "ok"),
            "cooldown_until": cooldown_until_iso,
            "last_success_at": stats.get("last_success_at") or None,
            "last_error": stats.get("last_error") or None,
        }
