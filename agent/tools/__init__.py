"""Tool registry.

TOOL_SPECS is the JSON-schema description the LLM sees; TOOL_FUNCTIONS maps
names to the Python implementations. To add a tool: write the function
(returning a dict, `{"error": ...}` on failure) and register it here —
nothing else in the agent changes.

RUN_ARTIFACTS keeps the raw result of each tool's most recent call so UIs
can render structured data (e.g. the options table) without re-parsing the
LLM's prose. It's reset per research run by agent.core — fine for a CLI or
a Streamlit session, not for concurrent multi-user serving.
"""
import logging

from agent.tools.filings import get_filings
from agent.tools.news import get_news
from agent.tools.options import get_options_chain
from agent.tools.price import get_price_and_technicals
from agent.tools.social import get_social_sentiment

# yfinance logs noisy non-fatal errors (e.g. 404s for ETFs with no earnings
# calendar); our tools already report real failures via {"error": ...}.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

_TICKER_PARAM = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string", "description": "Stock ticker symbol, e.g. 'AAPL'."}
    },
    "required": ["ticker"],
}

TOOL_SPECS = [
    {
        "name": "get_price_and_technicals",
        "description": (
            "Latest price, daily/weekly/monthly/YTD % changes, 50- and "
            "200-day moving averages, RSI(14), volume vs. 30-day average, "
            "and 52-week range for a stock ticker. Source: Yahoo Finance."
        ),
        "parameters": _TICKER_PARAM,
    },
    {
        "name": "get_news",
        "description": (
            "Recent news headlines and summaries for a stock ticker. "
            "Source: Yahoo Finance (plus Finnhub when configured)."
        ),
        "parameters": _TICKER_PARAM,
    },
    {
        "name": "get_filings",
        "description": (
            "Latest 8-K, 10-Q, and 10-K SEC filings for a ticker with dates, "
            "links, and key excerpts (Risk Factors for 10-K/10-Q, the event "
            "text for 8-K). Source: SEC EDGAR. US-listed filers only."
        ),
        "parameters": _TICKER_PARAM,
    },
    {
        "name": "get_social_sentiment",
        "description": (
            "Recent StockTwits posts with a bullish/bearish tally (plus top "
            "Reddit posts when configured). Noisy retail sentiment — treat "
            "as a contrarian-prone, low-reliability signal."
        ),
        "parameters": _TICKER_PARAM,
    },
    {
        "name": "get_options_chain",
        "description": (
            "Filtered, ranked option contracts for a directional trade idea. "
            "Applies transparent liquidity checks (volume, open interest, "
            "bid/ask spread) and returns up to two picks — one near-the-money, "
            "one slightly OTM — with mid premium, breakeven, Black-Scholes "
            "delta, IV, and risk warnings (short-dated risk, earnings IV "
            "crush). Source: Yahoo Finance, delayed ~15 minutes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol, e.g. 'AAPL'."},
                "expiration_window": {
                    "type": "string",
                    "enum": ["0dte", "3dte", "short", "medium", "long"],
                    "description": (
                        "0dte=same-day expiry, 3dte=within ~3 days, short=1-4 "
                        "weeks, medium=1-3 months, long=3+ months (LEAPS)."
                    ),
                },
                "direction": {
                    "type": "string",
                    "enum": ["bullish", "bearish"],
                    "description": (
                        "Your directional call: bullish selects calls, bearish "
                        "selects puts. Never call this tool with a neutral view."
                    ),
                },
            },
            "required": ["ticker", "expiration_window", "direction"],
        },
    },
]

TOOL_FUNCTIONS = {
    "get_price_and_technicals": get_price_and_technicals,
    "get_news": get_news,
    "get_filings": get_filings,
    "get_social_sentiment": get_social_sentiment,
    "get_options_chain": get_options_chain,
}

RUN_ARTIFACTS: dict[str, dict] = {}


def reset_artifacts() -> None:
    RUN_ARTIFACTS.clear()


def execute_tool(name: str, args: dict) -> dict:
    """Run a tool by name. Always returns a dict — errors come back as
    {"error": ...} so the LLM can see what failed and reason around it
    instead of the whole run crashing (free data sources are flaky)."""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"Unknown tool '{name}'. Available: {sorted(TOOL_FUNCTIONS)}"}
    try:
        result = fn(**args)
    except TypeError as exc:
        result = {"error": f"Bad arguments for {name}: {exc}"}
    except Exception as exc:  # noqa: BLE001 — surface anything to the LLM
        result = {"error": f"{name} failed unexpectedly: {exc}"}
    RUN_ARTIFACTS[name] = result
    return result
