from __future__ import annotations

import re
from dataclasses import dataclass

from app.models.market import Ticker
from app.schemas.news import RawNewsEvent

# Common English words / financial acronyms that collide with real US stock symbols
AMBIGUOUS_SYMBOLS: set[str] = {
    "A", "ALL", "AM", "AN", "ANY", "ARE", "AT", "BE", "BIG", "BY", "CAN", "CEO",
    "CPI", "DO", "ETF", "FDA", "FOR", "GDP", "GO", "HAS", "HE", "IPO", "IT",
    "LOW", "MAN", "NEW", "NEXT", "NOW", "ON", "ONE", "OR", "OUT", "PLAY", "RUN",
    "SEC", "SEE", "SO", "TECH", "TWO", "UP", "USA", "WAY", "WELL", "YOU",
    "ARM", "CAT", "COST", "COIN", "HOOD", "MA", "SHOP", "SNOW", "V",
}

_CASHTAG_RE = re.compile(r"\$([A-Z][A-Z0-9.\-]{0,6})\b")
_EXCHANGE_RE = re.compile(
    r"\(\s*(?:NASDAQ|NYSE|AMEX|NYSE\s*ARCA|OTC)\s*:\s*([A-Z][A-Z0-9.\-]{0,6})\s*\)",
    re.IGNORECASE,
)
_BARE_SYMBOL_RE = re.compile(r"\b([A-Z]{2,5})\b")


@dataclass
class ExtractedTicker:
    symbol: str
    role: str  # 'primary' | 'mentioned'
    confidence: float
    extraction_method: str


class TickerExtractor:
    """Multi-signal ticker extractor with strict ambiguous English-word disambiguation."""

    def __init__(self, universe: list[Ticker]) -> None:
        self.by_symbol: dict[str, Ticker] = {t.symbol.upper(): t for t in universe if t.is_active}
        self.alias_patterns: list[tuple[str, re.Pattern[str]]] = []
        for t in universe:
            if not t.is_active:
                continue
            names = [t.company_name]
            # Add simplified legal-suffix-stripped company name when >= 4 chars
            stripped = re.sub(
                r"\s*,?\s*\b(Inc\.?|Corp\.?|Corporation|plc|N\.V\.?|Ltd\.?|Company|Holdings|Group|Incorporated|A/S)\b",
                "",
                t.company_name,
                flags=re.IGNORECASE,
            ).strip(" .,")
            if len(stripped) >= 4:
                names.append(stripped)
            for alias in t.aliases or []:
                if alias and len(alias.strip()) >= 3:
                    names.append(alias.strip())
            seen_lower: set[str] = set()
            for name in names:
                nl = name.lower()
                if nl in seen_lower or len(nl) < 3:
                    continue
                seen_lower.add(nl)
                self.alias_patterns.append(
                    (t.symbol.upper(), re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE))
                )

    def _is_ambiguous(self, symbol: str) -> bool:
        ticker = self.by_symbol.get(symbol)
        return symbol in AMBIGUOUS_SYMBOLS or bool(ticker and ticker.requires_qualifier)

    def extract(self, event: RawNewsEvent) -> list[ExtractedTicker]:
        headline = event.headline or ""
        full_text = f"{headline}\n{event.teaser or ''}\n{event.body or ''}"
        found: dict[str, ExtractedTicker] = {}

        def record(symbol: str, confidence: float, method: str, in_headline: bool) -> None:
            sym = symbol.upper()
            if sym not in self.by_symbol:
                return
            role = "primary" if (in_headline or method == "provider_tag") and confidence >= 0.85 else "mentioned"
            prev = found.get(sym)
            if prev is None or confidence > prev.confidence or (
                role == "primary" and prev.role == "mentioned"
            ):
                found[sym] = ExtractedTicker(
                    symbol=sym,
                    role=role,
                    confidence=round(confidence, 3),
                    extraction_method=method,
                )

        # 1. Explicit provider metadata tags (highest trust for Benzinga/Finnhub stocks field)
        for tag in event.provider_tickers:
            sym = tag.strip().upper()
            if sym in self.by_symbol:
                in_hl = sym in headline.upper() or any(
                    s == sym and pat.search(headline) for s, pat in self.alias_patterns
                )
                record(sym, 0.92, "provider_tag", in_headline=in_hl or len(event.provider_tickers) <= 2)

        # 2. Explicit exchange qualifiers: (NASDAQ: NVDA), (NASDAQ: ON)
        for match in _EXCHANGE_RE.finditer(full_text):
            sym = match.group(1).upper()
            in_hl = match.start() < len(headline)
            record(sym, 0.98, "exchange_qualifier", in_headline=in_hl)

        # 3. Cashtags: $AAPL, $ON
        for match in _CASHTAG_RE.finditer(full_text):
            sym = match.group(1).upper()
            in_hl = match.start() < len(headline)
            record(sym, 0.98, "cashtag", in_headline=in_hl)

        # 4. Company name & alias boundary match
        for sym, pattern in self.alias_patterns:
            m = pattern.search(full_text)
            if m:
                in_hl = m.start() < len(headline)
                record(sym, 0.85, "company_alias", in_headline=in_hl)

        # 5. Bare uppercase ticker tokens (STRICTLY blocked for ambiguous English words!)
        for match in _BARE_SYMBOL_RE.finditer(headline):
            sym = match.group(1).upper()
            if sym not in self.by_symbol:
                continue
            if self._is_ambiguous(sym):
                continue
            record(sym, 0.86, "headline_symbol", in_headline=True)

        # Guard against multi-stock market roundups (4+ tickers in non-SEC articles)
        if event.provider != "sec_edgar" and len(found) >= 4:
            for sym, item in list(found.items()):
                found[sym] = ExtractedTicker(
                    symbol=item.symbol,
                    role="mentioned",
                    confidence=item.confidence,
                    extraction_method=item.extraction_method,
                )

        # Ensure highest-confidence matches appear first
        ordered = sorted(
            found.values(),
            key=lambda x: (x.role == "primary", x.confidence),
            reverse=True,
        )
        return ordered
