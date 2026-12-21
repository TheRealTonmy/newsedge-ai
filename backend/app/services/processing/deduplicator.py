from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.news import NewsArticle, StoryCluster
from app.schemas.news import SYNTHETIC_DATA_LABEL, RawNewsEvent

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "mod",
    "s",
    "fbclid",
    "gclid",
}
_PREFIX_RE = re.compile(
    r"^(\[SYNTHETIC TEST DATA\]|BREAKING:?|UPDATE\s*\d*:?|ALERT:?|BRIEF-|\*?TOP STORY:?)\s*",
    re.IGNORECASE,
)
_RECAP_PATTERNS = [
    re.compile(r"\bwhy\s+.+\s+shares\s+are\s+(moving|rising|falling|surging|sliding)\b", re.I),
    re.compile(r"\b(midday|morning|afternoon|premarket|after-hours)\s+movers\b", re.I),
    re.compile(r"\bstocks?\s+(moving|making\s+the\s+biggest\s+moves)\b", re.I),
    re.compile(r"\bwhat\s+to\s+watch\b", re.I),
    re.compile(r"\bearnings\s+preview\b", re.I),
    re.compile(r"\bweek\s+ahead\b", re.I),
    re.compile(r"\bhere'?s\s+why\b", re.I),
    re.compile(r"\bjim\s+cramer\b", re.I),
    re.compile(r"\bno[- ]brainer\b", re.I),
    re.compile(r"\bvalue\s+trap\b", re.I),
    re.compile(r"\bshould\s+you\s+buy\b", re.I),
    re.compile(r"\bis\s+it\s+a\s+buy\b", re.I),
    re.compile(r"\bstocks?\s+to\s+buy\b", re.I),
    re.compile(r"\btop\s+\d+\s+stocks?\b", re.I),
    re.compile(r"\bstock\s+market\s+today\b", re.I),
    re.compile(r"\bprice\s+prediction\b", re.I),
    re.compile(r"\bwall\s+street\s+thinks\b", re.I),
    re.compile(r"\b\d+\s+reasons?\s+to\s+(buy|sell)\b", re.I),
]
_CASHTAG_EXTRACT_RE = re.compile(r"\$([A-Z][A-Z0-9.\-]{0,6})\b")
_EXCHANGE_EXTRACT_RE = re.compile(
    r"\(\s*(?:NASDAQ|NYSE|AMEX|NYSE\s*ARCA|OTC)\s*:\s*([A-Z][A-Z0-9.\-]{0,6})\s*\)",
    re.I,
)
_SEC_CIK_EXTRACT_RE = re.compile(r"\((\d{10})\)")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "of", "to", "in", "on", "at", "by",
    "with", "from", "as", "is", "are", "was", "were", "be", "has", "have", "its",
}

_TIER_1_SOURCES = (
    "sec edgar", "sec press releases", "reuters", "bloomberg", "wsj",
    "wall street journal", "sec filing", "sec.gov", "fda", "dow jones",
    "cnbc", "financial times", "associated press", "business wire",
    "globe newswire", "globenewswire", "company ir feed",
)
_TIER_2_SOURCES = (
    "benzinga", "pr newswire", "barron", "marketwatch", "yahoo finance",
    "investor's business daily",
)
_TIER_3_OPINION_SOURCES = (
    "seeking alpha", "zacks", "motley fool", "investorplace", "24/7 wall st",
)


def score_source_credibility(
    source_name: str, provider: str, importance_rank: int | None = None
) -> tuple[int, float]:
    """Return (tier 1-3, credibility_score 0..1)."""
    lowered = source_name.lower()
    if provider == "sec_edgar" or "sec edgar" in lowered:
        base = 0.98
        tier = 1
    elif any(name in lowered for name in _TIER_1_SOURCES):
        base = 0.94
        tier = 1
    elif any(name in lowered for name in _TIER_3_OPINION_SOURCES):
        base = 0.55
        tier = 3
    elif provider == "benzinga" or any(name in lowered for name in _TIER_2_SOURCES):
        base = 0.80
        tier = 2
    elif "blog" in lowered or "rumor" in lowered or "social" in lowered:
        base = 0.35
        tier = 3
    else:
        base = 0.65
        tier = 3

    if importance_rank is not None:
        if importance_rank >= 5:
            base = min(0.98, base + 0.04)
        elif importance_rank == 1:
            base = max(0.20, base - 0.15)
    return tier, round(base, 4)


def canonicalize_url(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    cleaned = urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            urlencode(sorted(filtered_query)),
            "",
        )
    )
    return cleaned


def hash_url(url: str | None) -> str | None:
    canonical = canonicalize_url(url)
    if not canonical:
        return None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_headline(headline: str) -> str:
    text = headline.strip()
    # Strip repeated wire prefixes
    for _ in range(4):
        next_text = _PREFIX_RE.sub("", text).strip()
        if next_text == text:
            break
        text = next_text
    # Remove cashtags and exchange qualifiers for similarity matching
    text = re.sub(r"\((?:NASDAQ|NYSE|AMEX|OTC|ARCA):\s*[A-Z.\-]+\)", "", text, flags=re.I)
    text = re.sub(r"\$[A-Z]{1,6}\b", "", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def tokenize_headline(normalized: str) -> set[str]:
    return {
        tok
        for tok in _TOKEN_RE.findall(normalized)
        if tok not in _STOPWORDS and len(tok) > 1
    }


def compute_simhash(normalized: str) -> int:
    """Compute a signed 64-bit SimHash suitable for PostgreSQL BIGINT."""
    tokens = sorted(tokenize_headline(normalized))
    if not tokens:
        return 0
    weights = [0] * 64
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, byteorder="big", signed=False)
        for i in range(64):
            weights[i] += 1 if ((val >> i) & 1) else -1
    fp = 0
    for i in range(64):
        if weights[i] > 0:
            fp |= 1 << i
    # Convert unsigned 64-bit to signed int64 for Postgres BIGINT
    if fp >= (1 << 63):
        fp -= 1 << 64
    return fp


def hamming_distance_64(a: int, b: int) -> int:
    ua = a & ((1 << 64) - 1)
    ub = b & ((1 << 64) - 1)
    return (ua ^ ub).bit_count()


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union)


def detect_recap_headline(headline: str) -> bool:
    return any(pattern.search(headline) for pattern in _RECAP_PATTERNS)


def compute_age_decayed_novelty(
    published_at: datetime, now: datetime | None = None
) -> float:
    ref = now or datetime.now(timezone.utc)
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    age_minutes = max(0.0, (ref - published_at).total_seconds() / 60.0)
    return round(math.exp(-age_minutes / 45.0), 4)


@dataclass
class DedupResult:
    is_exact_duplicate: bool
    is_near_duplicate: bool
    is_recap: bool
    novelty_score: float
    source_credibility_tier: int
    source_credibility_score: float
    story_cluster_id: uuid.UUID | None = None
    cluster_article_count: int = 1
    url_hash: str | None = None


def _extract_explicit_tickers(event: RawNewsEvent) -> set[str]:
    tickers: set[str] = {
        t.strip().upper() for t in event.provider_tickers if t and t.strip()
    }
    hl = event.headline or ""
    for m in _CASHTAG_EXTRACT_RE.finditer(hl):
        tickers.add(m.group(1).upper())
    for m in _EXCHANGE_EXTRACT_RE.finditer(hl):
        tickers.add(m.group(1).upper())
    return tickers


def _extract_headline_tickers(text: str) -> set[str]:
    tickers: set[str] = set()
    for m in _CASHTAG_EXTRACT_RE.finditer(text or ""):
        tickers.add(m.group(1).upper())
    for m in _EXCHANGE_EXTRACT_RE.finditer(text or ""):
        tickers.add(m.group(1).upper())
    return tickers


def _extract_sec_ciks(text: str) -> set[str]:
    return {m.group(1) for m in _SEC_CIK_EXTRACT_RE.finditer(text or "")}


class NewsDeduplicator:
    """Three-layer deduplicator: L1 exact, L2 SimHash/Jaccard cluster, L3 recap/age decay."""

    def __init__(self, cluster_lookback_hours: int = 24) -> None:
        self.cluster_lookback_hours = cluster_lookback_hours
        self._local_cluster_tickers: dict[uuid.UUID, set[str]] = {}

    async def evaluate(
        self,
        event: RawNewsEvent,
        session: AsyncSession,
        redis: aioredis.Redis | None = None,
    ) -> DedupResult:
        tier, cred_score = score_source_credibility(
            event.source_name, event.provider, event.importance_rank
        )
        url_digest = hash_url(event.url)

        # L1 Exact Dedup: (provider, external_id) or url_hash
        exact_redis_key = f"dedup:ext:{event.provider}:{event.external_id}"
        if redis is not None:
            if await redis.exists(exact_redis_key):
                return DedupResult(
                    is_exact_duplicate=True,
                    is_near_duplicate=False,
                    is_recap=False,
                    novelty_score=0.0,
                    source_credibility_tier=tier,
                    source_credibility_score=cred_score,
                    url_hash=url_digest,
                )
            if url_digest and await redis.exists(f"dedup:url:{url_digest}"):
                return DedupResult(
                    is_exact_duplicate=True,
                    is_near_duplicate=False,
                    is_recap=False,
                    novelty_score=0.0,
                    source_credibility_tier=tier,
                    source_credibility_score=cred_score,
                    url_hash=url_digest,
                )

        existing = await session.execute(
            select(NewsArticle.id).where(
                NewsArticle.provider == event.provider,
                NewsArticle.external_id == event.external_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return DedupResult(
                is_exact_duplicate=True,
                is_near_duplicate=False,
                is_recap=False,
                novelty_score=0.0,
                source_credibility_tier=tier,
                source_credibility_score=cred_score,
                url_hash=url_digest,
            )

        if url_digest:
            existing_url = await session.execute(
                select(NewsArticle.id).where(NewsArticle.url_hash == url_digest).limit(1)
            )
            if existing_url.scalar_one_or_none() is not None:
                return DedupResult(
                    is_exact_duplicate=True,
                    is_near_duplicate=False,
                    is_recap=False,
                    novelty_score=0.0,
                    source_credibility_tier=tier,
                    source_credibility_score=cred_score,
                    url_hash=url_digest,
                )

        # L2 Near-Duplicate Story Clustering (24h window)
        normalized = normalize_headline(event.headline)
        tokens = tokenize_headline(normalized)
        simhash = compute_simhash(normalized)
        event_tickers = _extract_explicit_tickers(event)
        event_ciks = _extract_sec_ciks(event.headline)
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=self.cluster_lookback_hours)

        recent_clusters = (
            await session.execute(
                select(StoryCluster)
                .where(StoryCluster.last_seen_at >= cutoff)
                .order_by(StoryCluster.last_seen_at.desc())
                .limit(500)
            )
        ).scalars().all()

        is_event_synthetic = bool(event.is_synthetic or event.provider == "synthetic_fixture")
        matched_cluster: StoryCluster | None = None
        for cluster in recent_clusters:
            is_cluster_synthetic = cluster.canonical_headline.startswith("[synthetic] ")
            if is_event_synthetic != is_cluster_synthetic:
                continue
            cluster_hl = cluster.canonical_headline.removeprefix("[synthetic] ")
            dist = hamming_distance_64(simhash, cluster.simhash)
            cluster_tokens = tokenize_headline(cluster_hl)
            jaccard = jaccard_similarity(tokens, cluster_tokens)
            if dist <= 10 or jaccard >= 0.62:
                # Guard against cross-company cluster collisions (e.g. boilerplate SEC 8-Ks)
                cluster_ciks = _extract_sec_ciks(cluster_hl)
                if event_ciks and cluster_ciks and not (event_ciks & cluster_ciks):
                    continue
                if event_tickers:
                    cluster_tickers = _extract_headline_tickers(cluster_hl)
                    if redis is not None:
                        raw_syms = await redis.smembers(f"cluster:tickers:{cluster.id}")
                        cluster_tickers.update(str(s).upper() for s in (raw_syms or ()))
                    if cluster.id in self._local_cluster_tickers:
                        cluster_tickers.update(self._local_cluster_tickers[cluster.id])
                    if cluster_tickers and not (event_tickers & cluster_tickers):
                        continue
                matched_cluster = cluster
                break

        base_novelty = compute_age_decayed_novelty(event.published_at, now=now)
        is_near_dup = False
        if matched_cluster is not None:
            matched_cluster.article_count += 1
            matched_cluster.last_seen_at = now
            cluster_id = matched_cluster.id
            cluster_count = matched_cluster.article_count
            is_near_dup = True
            novelty = min(base_novelty, 0.30)
        else:
            stored_headline = normalized or event.headline.lower()
            if is_event_synthetic:
                stored_headline = f"[synthetic] {stored_headline}"
            new_cluster = StoryCluster(
                id=uuid.uuid4(),
                canonical_headline=stored_headline,
                simhash=simhash,
                first_seen_at=now,
                last_seen_at=now,
                article_count=1,
            )
            session.add(new_cluster)
            await session.flush()
            cluster_id = new_cluster.id
            cluster_count = 1
            novelty = base_novelty

        if event_tickers:
            if len(self._local_cluster_tickers) >= 1000:
                self._local_cluster_tickers.clear()
            self._local_cluster_tickers.setdefault(cluster_id, set()).update(event_tickers)
            if redis is not None:
                c_key = f"cluster:tickers:{cluster_id}"
                await redis.sadd(c_key, *sorted(event_tickers))
                await redis.expire(c_key, 172_800)

        # L3 Recap / Retrospective Filter
        is_recap = detect_recap_headline(event.headline)
        if is_recap:
            novelty = min(novelty, 0.25)

        if redis is not None:
            await redis.set(exact_redis_key, "1", ex=86_400)
            if url_digest:
                await redis.set(f"dedup:url:{url_digest}", "1", ex=86_400)

        return DedupResult(
            is_exact_duplicate=False,
            is_near_duplicate=is_near_dup,
            is_recap=is_recap,
            novelty_score=round(novelty, 4),
            source_credibility_tier=tier,
            source_credibility_score=cred_score,
            story_cluster_id=cluster_id,
            cluster_article_count=cluster_count,
            url_hash=url_digest,
        )

    @staticmethod
    def ensure_synthetic_label(event: RawNewsEvent) -> tuple[bool, str | None]:
        if event.is_synthetic or event.provider == "synthetic_fixture":
            return True, event.data_source_label or SYNTHETIC_DATA_LABEL
        return False, None
