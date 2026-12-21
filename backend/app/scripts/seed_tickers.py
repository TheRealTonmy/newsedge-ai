"""Seed factual US equity reference ticker universe (symbols, names, exchanges, sectors).

NOTE: Contains zero invented prices, market caps, or performance statistics.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import dispose_engine, get_session_factory
from app.models.market import Ticker

# Factual US exchange listings (market_cap intentionally left None until live provider supplies it).
REFERENCE_TICKERS: list[dict[str, Any]] = [
    {"symbol": "AAPL", "company_name": "Apple Inc.", "exchange": "NASDAQ", "sector": "Technology", "aliases": ["Apple", "iPhone maker"], "requires_qualifier": False},
    {"symbol": "MSFT", "company_name": "Microsoft Corporation", "exchange": "NASDAQ", "sector": "Technology", "aliases": ["Microsoft"], "requires_qualifier": False},
    {"symbol": "NVDA", "company_name": "NVIDIA Corporation", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["NVIDIA", "Nvidia"], "requires_qualifier": False},
    {"symbol": "AMZN", "company_name": "Amazon.com Inc.", "exchange": "NASDAQ", "sector": "Consumer Discretionary", "aliases": ["Amazon", "AWS"], "requires_qualifier": False},
    {"symbol": "GOOGL", "company_name": "Alphabet Inc.", "exchange": "NASDAQ", "sector": "Communication Services", "aliases": ["Alphabet", "Google"], "requires_qualifier": False},
    {"symbol": "META", "company_name": "Meta Platforms Inc.", "exchange": "NASDAQ", "sector": "Communication Services", "aliases": ["Meta Platforms", "Facebook"], "requires_qualifier": False},
    {"symbol": "TSLA", "company_name": "Tesla Inc.", "exchange": "NASDAQ", "sector": "Automotive", "aliases": ["Tesla"], "requires_qualifier": False},
    {"symbol": "AVGO", "company_name": "Broadcom Inc.", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Broadcom"], "requires_qualifier": False},
    {"symbol": "AMD", "company_name": "Advanced Micro Devices Inc.", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Advanced Micro Devices"], "requires_qualifier": False},
    {"symbol": "INTC", "company_name": "Intel Corporation", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Intel"], "requires_qualifier": False},
    {"symbol": "QCOM", "company_name": "QUALCOMM Incorporated", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Qualcomm"], "requires_qualifier": False},
    {"symbol": "MU", "company_name": "Micron Technology Inc.", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Micron", "Micron Technology"], "requires_qualifier": False},
    {"symbol": "TSM", "company_name": "Taiwan Semiconductor Manufacturing", "exchange": "NYSE", "sector": "Semiconductors", "aliases": ["TSMC", "Taiwan Semiconductor"], "requires_qualifier": False},
    {"symbol": "ASML", "company_name": "ASML Holding N.V.", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["ASML"], "requires_qualifier": False},
    {"symbol": "ARM", "company_name": "Arm Holdings plc", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["Arm Holdings"], "requires_qualifier": True},
    {"symbol": "SMCI", "company_name": "Super Micro Computer Inc.", "exchange": "NASDAQ", "sector": "Technology", "aliases": ["Super Micro", "Supermicro"], "requires_qualifier": False},
    {"symbol": "PLTR", "company_name": "Palantir Technologies Inc.", "exchange": "NASDAQ", "sector": "Software", "aliases": ["Palantir"], "requires_qualifier": False},
    {"symbol": "CRM", "company_name": "Salesforce Inc.", "exchange": "NYSE", "sector": "Software", "aliases": ["Salesforce"], "requires_qualifier": False},
    {"symbol": "ORCL", "company_name": "Oracle Corporation", "exchange": "NYSE", "sector": "Software", "aliases": ["Oracle"], "requires_qualifier": False},
    {"symbol": "NFLX", "company_name": "Netflix Inc.", "exchange": "NASDAQ", "sector": "Communication Services", "aliases": ["Netflix"], "requires_qualifier": False},
    {"symbol": "ADBE", "company_name": "Adobe Inc.", "exchange": "NASDAQ", "sector": "Software", "aliases": ["Adobe"], "requires_qualifier": False},
    {"symbol": "PANW", "company_name": "Palo Alto Networks Inc.", "exchange": "NASDAQ", "sector": "Cybersecurity", "aliases": ["Palo Alto Networks"], "requires_qualifier": False},
    {"symbol": "CRWD", "company_name": "CrowdStrike Holdings Inc.", "exchange": "NASDAQ", "sector": "Cybersecurity", "aliases": ["CrowdStrike"], "requires_qualifier": False},
    {"symbol": "SNOW", "company_name": "Snowflake Inc.", "exchange": "NYSE", "sector": "Software", "aliases": ["Snowflake"], "requires_qualifier": True},
    {"symbol": "UBER", "company_name": "Uber Technologies Inc.", "exchange": "NYSE", "sector": "Technology", "aliases": ["Uber"], "requires_qualifier": False},
    {"symbol": "SHOP", "company_name": "Shopify Inc.", "exchange": "NASDAQ", "sector": "Technology", "aliases": ["Shopify"], "requires_qualifier": True},
    {"symbol": "COIN", "company_name": "Coinbase Global Inc.", "exchange": "NASDAQ", "sector": "Financials", "aliases": ["Coinbase"], "requires_qualifier": True},
    {"symbol": "HOOD", "company_name": "Robinhood Markets Inc.", "exchange": "NASDAQ", "sector": "Financials", "aliases": ["Robinhood"], "requires_qualifier": True},
    {"symbol": "JPM", "company_name": "JPMorgan Chase & Co.", "exchange": "NYSE", "sector": "Financials", "aliases": ["JPMorgan", "JP Morgan"], "requires_qualifier": False},
    {"symbol": "GS", "company_name": "The Goldman Sachs Group Inc.", "exchange": "NYSE", "sector": "Financials", "aliases": ["Goldman Sachs"], "requires_qualifier": False},
    {"symbol": "MS", "company_name": "Morgan Stanley", "exchange": "NYSE", "sector": "Financials", "aliases": ["Morgan Stanley"], "requires_qualifier": False},
    {"symbol": "BAC", "company_name": "Bank of America Corporation", "exchange": "NYSE", "sector": "Financials", "aliases": ["Bank of America"], "requires_qualifier": False},
    {"symbol": "V", "company_name": "Visa Inc.", "exchange": "NYSE", "sector": "Financials", "aliases": ["Visa"], "requires_qualifier": True},
    {"symbol": "MA", "company_name": "Mastercard Incorporated", "exchange": "NYSE", "sector": "Financials", "aliases": ["Mastercard"], "requires_qualifier": True},
    {"symbol": "BRK.B", "company_name": "Berkshire Hathaway Inc.", "exchange": "NYSE", "sector": "Financials", "aliases": ["Berkshire Hathaway"], "requires_qualifier": False},
    {"symbol": "LLY", "company_name": "Eli Lilly and Company", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["Eli Lilly"], "requires_qualifier": False},
    {"symbol": "UNH", "company_name": "UnitedHealth Group Incorporated", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["UnitedHealth"], "requires_qualifier": False},
    {"symbol": "JNJ", "company_name": "Johnson & Johnson", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["Johnson & Johnson"], "requires_qualifier": False},
    {"symbol": "PFE", "company_name": "Pfizer Inc.", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["Pfizer"], "requires_qualifier": False},
    {"symbol": "MRNA", "company_name": "Moderna Inc.", "exchange": "NASDAQ", "sector": "Biotechnology", "aliases": ["Moderna"], "requires_qualifier": False},
    {"symbol": "BIIB", "company_name": "Biogen Inc.", "exchange": "NASDAQ", "sector": "Biotechnology", "aliases": ["Biogen"], "requires_qualifier": False},
    {"symbol": "REGN", "company_name": "Regeneron Pharmaceuticals Inc.", "exchange": "NASDAQ", "sector": "Biotechnology", "aliases": ["Regeneron"], "requires_qualifier": False},
    {"symbol": "ABBV", "company_name": "AbbVie Inc.", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["AbbVie"], "requires_qualifier": False},
    {"symbol": "NVO", "company_name": "Novo Nordisk A/S", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["Novo Nordisk"], "requires_qualifier": False},
    {"symbol": "XOM", "company_name": "Exxon Mobil Corporation", "exchange": "NYSE", "sector": "Energy", "aliases": ["ExxonMobil", "Exxon Mobil", "Exxon"], "requires_qualifier": False},
    {"symbol": "CVX", "company_name": "Chevron Corporation", "exchange": "NYSE", "sector": "Energy", "aliases": ["Chevron"], "requires_qualifier": False},
    {"symbol": "BA", "company_name": "The Boeing Company", "exchange": "NYSE", "sector": "Industrials", "aliases": ["Boeing"], "requires_qualifier": False},
    {"symbol": "LMT", "company_name": "Lockheed Martin Corporation", "exchange": "NYSE", "sector": "Industrials", "aliases": ["Lockheed Martin"], "requires_qualifier": False},
    {"symbol": "CAT", "company_name": "Caterpillar Inc.", "exchange": "NYSE", "sector": "Industrials", "aliases": ["Caterpillar"], "requires_qualifier": True},
    {"symbol": "GE", "company_name": "GE Aerospace", "exchange": "NYSE", "sector": "Industrials", "aliases": ["GE Aerospace", "General Electric"], "requires_qualifier": False},
    {"symbol": "WMT", "company_name": "Walmart Inc.", "exchange": "NYSE", "sector": "Consumer Staples", "aliases": ["Walmart"], "requires_qualifier": False},
    {"symbol": "COST", "company_name": "Costco Wholesale Corporation", "exchange": "NASDAQ", "sector": "Consumer Staples", "aliases": ["Costco"], "requires_qualifier": True},
    {"symbol": "DIS", "company_name": "The Walt Disney Company", "exchange": "NYSE", "sector": "Communication Services", "aliases": ["Disney", "Walt Disney"], "requires_qualifier": False},
    {"symbol": "RIVN", "company_name": "Rivian Automotive Inc.", "exchange": "NASDAQ", "sector": "Automotive", "aliases": ["Rivian"], "requires_qualifier": False},
    {"symbol": "SPY", "company_name": "SPDR S&P 500 ETF Trust", "exchange": "NYSE ARCA", "sector": "ETF", "aliases": ["S&P 500 ETF"], "requires_qualifier": False},
    {"symbol": "QQQ", "company_name": "Invesco QQQ Trust", "exchange": "NASDAQ", "sector": "ETF", "aliases": ["Nasdaq 100 ETF"], "requires_qualifier": False},
    # Ambiguous English-word ticker symbols (require qualifier, cashtag, company name, or provider tag)
    {"symbol": "ON", "company_name": "ON Semiconductor Corporation", "exchange": "NASDAQ", "sector": "Semiconductors", "aliases": ["ON Semiconductor", "onsemi"], "requires_qualifier": True},
    {"symbol": "IT", "company_name": "Gartner Inc.", "exchange": "NYSE", "sector": "Technology", "aliases": ["Gartner"], "requires_qualifier": True},
    {"symbol": "A", "company_name": "Agilent Technologies Inc.", "exchange": "NYSE", "sector": "Healthcare", "aliases": ["Agilent Technologies", "Agilent"], "requires_qualifier": True},
    {"symbol": "ALL", "company_name": "The Allstate Corporation", "exchange": "NYSE", "sector": "Financials", "aliases": ["Allstate"], "requires_qualifier": True},
    {"symbol": "NOW", "company_name": "ServiceNow Inc.", "exchange": "NYSE", "sector": "Software", "aliases": ["ServiceNow"], "requires_qualifier": True},
    {"symbol": "LOW", "company_name": "Lowe's Companies Inc.", "exchange": "NYSE", "sector": "Consumer Discretionary", "aliases": ["Lowe's", "Lowes"], "requires_qualifier": True},
    {"symbol": "RUN", "company_name": "Sunrun Inc.", "exchange": "NASDAQ", "sector": "Energy", "aliases": ["Sunrun"], "requires_qualifier": True},
    # Dedicated clearly labeled synthetic test ticker for illiquid penny-stock & dilution guard tests
    {"symbol": "SYNP", "company_name": "[SYNTHETIC TEST] Synthetic Penny Bio Corp", "exchange": "OTC", "sector": "Synthetic Test Fixture", "aliases": ["Synthetic Penny Bio"], "requires_qualifier": True},
]


async def seed_tickers(session: AsyncSession) -> int:
    for item in REFERENCE_TICKERS:
        stmt = (
            insert(Ticker)
            .values(
                symbol=item["symbol"],
                company_name=item["company_name"],
                exchange=item["exchange"],
                sector=item["sector"],
                market_cap=None,
                aliases=item["aliases"],
                requires_qualifier=item["requires_qualifier"],
                is_active=True,
            )
            .on_conflict_do_update(
                index_elements=["symbol"],
                set_={
                    "company_name": item["company_name"],
                    "exchange": item["exchange"],
                    "sector": item["sector"],
                    "aliases": item["aliases"],
                    "requires_qualifier": item["requires_qualifier"],
                    "is_active": True,
                },
            )
        )
        await session.execute(stmt)
    await session.commit()
    return len(REFERENCE_TICKERS)


async def main() -> None:
    session_factory = get_session_factory()
    async with session_factory() as session:
        count = await seed_tickers(session)
        print(f"Seeded {count} reference tickers.")
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
