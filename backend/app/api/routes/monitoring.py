from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.config import diagnose_gemini_key_shape, get_settings
from app.core.redis import get_redis_client
from app.services.quota.quota_manager import QuotaManager

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/dashboard")
async def monitoring_dashboard() -> dict[str, Any]:
    """Comprehensive free-first API, quota, health, freshness, and limitation telemetry."""
    settings = get_settings()
    redis = get_redis_client()
    quota = QuotaManager(redis)

    deferred_depth = await quota.get_deferred_queue_depth()

    ai_metrics = await quota.get_provider_metrics(
        "gemini",
        rpm_limit=settings.effective_gemini_rpm,
        tpm_limit=settings.gemini_tpm_limit,
        rpd_limit=settings.effective_gemini_rpd,
    )
    ai_last_err = str(ai_metrics.get("last_error") or "")
    ai_auth_err = (
        ai_metrics.get("rate_limit_status") == "auth_error"
        or "API_KEY_INVALID" in ai_last_err.upper()
        or "401" in ai_last_err
        or "403" in ai_last_err
    )
    key_diag = diagnose_gemini_key_shape(settings.clean_gemini_api_key)
    ai_info = {
        "provider_id": "gemini",
        "model": settings.resolved_gemini_model,
        "is_free_tier": True,
        "gemini_only_enforced": True,
        "configured": settings.gemini_configured,
        "status": (
            "invalid_api_key"
            if ai_auth_err
            else (
                "quota_limited"
                if ai_metrics["rate_limit_status"] in ("rpd_exhausted", "rpm_throttled", "tpm_throttled")
                else ("active" if settings.gemini_configured else "awaiting_gemini_api_key")
            )
        ),
        "deferred_queue_depth": deferred_depth,
        "auto_paid_fallback": False,
        "key_diagnostic": key_diag,
        **ai_metrics,
    }

    # News providers telemetry
    news_specs = [
        ("sec_edgar", "SEC EDGAR (8-K / 6-K / S-3 / PR)", True, False, settings.enable_free_news_sources, "real_time"),
        ("company_ir", "Company IR & Wires (GlobeNewswire / Business Wire / PRN / FDA)", True, False, settings.enable_free_news_sources, "real_time"),
        ("financial_rss", "Financial RSS (MarketWatch / CNBC / Yahoo Ticker RSS)", True, False, settings.enable_free_news_sources, "delayed"),
        ("finnhub", "Finnhub News (Optional)", True, True, settings.finnhub_configured, "real_time"),
        ("benzinga", "Benzinga News (Optional)", False, True, settings.benzinga_configured, "real_time"),
    ]
    news_providers = []
    for pid, label, is_free, is_opt, configured, freshness in news_specs:
        m = await quota.get_provider_metrics(f"news:{pid}")
        news_providers.append(
            {
                "provider_id": pid,
                "label": label,
                "is_free": is_free,
                "is_optional": is_opt,
                "configured": configured,
                "status": "active" if configured else ("optional_not_configured" if is_opt else "disabled"),
                "freshness_mode": freshness if configured else "unavailable",
                "requests_ok": m["requests_ok"],
                "requests_err": m["requests_err"],
                "items_fetched": m["items_fetched"],
                "rate_limit_status": m["rate_limit_status"],
                "last_success_at": m["last_success_at"],
                "last_error": m["last_error"],
            }
        )

    # Market data providers telemetry
    market_specs = [
        ("yahoo_finance", "Yahoo Finance Chart v8 (Free OHLCV + RVOL)", True, False, settings.enable_free_market_sources, "delayed_or_real_time"),
        ("cnbc_quote", "CNBC Quote JSON (Free Fallback)", True, False, settings.enable_free_market_sources, "delayed_or_real_time"),
        ("massive", "Massive Market Data (Optional L1/Aggs)", False, True, settings.massive_configured, "delayed_or_real_time"),
        ("finnhub_quote", "Finnhub Quote (Optional)", True, True, settings.finnhub_configured, "real_time"),
    ]
    market_providers = []
    massive_auth_failed = False
    for pid, label, is_free, is_opt, configured, freshness in market_specs:
        m = await quota.get_provider_metrics(f"market:{pid}")
        err_text = str(m.get("last_error") or "")
        is_auth_err = configured and ("401" in err_text or "403" in err_text) and m["requests_ok"] == 0
        if pid == "massive" and is_auth_err:
            massive_auth_failed = True
        market_providers.append(
            {
                "provider_id": pid,
                "label": label,
                "is_free": is_free,
                "is_optional": is_opt,
                "configured": configured,
                "status": (
                    "auth_error"
                    if is_auth_err
                    else ("active" if configured else ("optional_not_configured" if is_opt else "disabled"))
                ),
                "freshness_mode": freshness if (configured and not is_auth_err) else "unavailable",
                "requests_ok": m["requests_ok"],
                "requests_err": m["requests_err"],
                "cache_hits": m["cache_hits"],
                "rate_limit_status": m["rate_limit_status"],
                "last_success_at": m["last_success_at"],
                "last_error": m["last_error"],
            }
        )

    limitations = []
    if not settings.gemini_configured:
        limitations.append(
            "GEMINI_API_KEY not set — free news & market data still run, but live AI catalyst extraction is paused."
        )
    elif ai_info.get("status") == "invalid_api_key":
        if not key_diag["matches_aiza_format"]:
            limitations.append(
                f"GEMINI_API_KEY was rejected by Google AI Studio (API_KEY_INVALID). {key_diag['hint']}"
            )
        else:
            limitations.append(
                "GEMINI_API_KEY was rejected by Google AI Studio (API_KEY_INVALID) — verify or regenerate a raw 39-character AIza... key at https://aistudio.google.com/apikey."
            )
    if not settings.massive_configured or massive_auth_failed:
        limitations.append(
            "Massive L1 quotes unavailable (unconfigured or unauthorized) — falling back to Yahoo Finance / CNBC free feeds; Gate 5 enforces a stricter $5+ / $20M+ 20d dollar-volume tier."
        )
    if not settings.benzinga_configured:
        limitations.append(
            "BENZINGA_API_KEY not configured (optional) — replaced cleanly by SEC EDGAR, Company IR wires, FDA RSS, MarketWatch, CNBC, and Yahoo Finance RSS."
        )
    if not settings.finnhub_configured:
        limitations.append(
            "FINNHUB_API_KEY not configured (optional) — secondary paid/token news & quote stream skipped."
        )

    discord_configured = settings.discord_configured
    if not discord_configured:
        discord_configured = bool(await redis.hget("discord:config", "webhook_url"))

    return {
        "architecture_mode": "free_first",
        "zero_unexpected_spend": True,
        "discord_phase2_configured": discord_configured,
        "ai_provider": ai_info,
        "news_providers": news_providers,
        "market_providers": market_providers,
        "limitations": limitations,
        "feature_availability": {
            "ai_catalyst_analysis": settings.gemini_configured,
            "free_sec_edgar_filings": settings.enable_free_news_sources,
            "free_company_ir_wires": settings.enable_free_news_sources,
            "free_financial_rss": settings.enable_free_news_sources,
            "free_market_ohlcv_rvol": settings.enable_free_market_sources,
            "l1_bid_ask_spread": settings.massive_configured,
            "optional_benzinga_stream": settings.benzinga_configured,
            "optional_finnhub_stream": settings.finnhub_configured,
            "discord_phase2_alerts": discord_configured,
            "auto_trade_execution": False,
        },
    }
