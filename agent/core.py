"""Top-level entry: research(ticker) -> report + artifacts.

Shared by the CLI and the Streamlit UI.
"""
import datetime as dt
import re

from agent.llm import run_agent
from agent.prompts import SYSTEM_PROMPT
from agent.tools import RUN_ARTIFACTS, reset_artifacts
from agent.tools.options import WINDOWS

# Letters/digits plus the separators Yahoo uses (BRK-B, RDS.A, ^GSPC).
_TICKER_RE = re.compile(r"^[A-Z0-9.\-^]{1,10}$")


def research(ticker: str, log=print, options_window: str | None = "short") -> dict:
    """Run the full agent loop for one ticker.

    options_window: one of agent.tools.options.WINDOWS keys, or None/"none"
    to skip options analysis.

    Returns {"report": markdown, "provider": name, "artifacts": {tool: raw result}}.
    """
    ticker = ticker.strip().upper()
    if not _TICKER_RE.match(ticker):
        raise ValueError(
            f"'{ticker}' doesn't look like a stock ticker (expected something "
            "like AAPL, MSFT, or BRK-B)."
        )

    window = (options_window or "none").strip().lower()
    if window != "none" and window not in WINDOWS:
        raise ValueError(f"Unknown options window '{window}'. Use one of: {list(WINDOWS)} or 'none'.")

    user_prompt = (
        f"Today is {dt.date.today().isoformat()}. Research the stock {ticker} "
        "and produce the report. Start by calling all of your data tools."
    )
    if window == "none":
        user_prompt += (
            " The user did NOT request options analysis: do not call "
            "get_options_chain, and in the 'Options strategy' section write "
            "exactly 'Options analysis not requested.'"
        )
    else:
        user_prompt += (
            f" The user requested an options strategy with expiration_window="
            f"'{window}' ({WINDOWS[window][2]}). After forming your directional "
            f"call from the data, call get_options_chain(ticker='{ticker}', "
            f"expiration_window='{window}', direction=<your call>). If your "
            "call is Neutral, skip the tool and explain that there is no clear "
            "directional options play. The user DID request options analysis, "
            "so never write 'Options analysis not requested.'"
        )

    reset_artifacts()
    report, provider = run_agent(SYSTEM_PROMPT, user_prompt, log=log)
    log(f"-> Report generated via {provider}.")

    # The disclaimer is a hard requirement — enforce it in code rather than
    # trusting the model to keep the template's footer.
    report = report.strip()
    if "not financial advice" not in report.lower():
        report += "\n\n---\n*Not financial advice. Educational tool only.*"

    return {
        "report": report,
        "provider": provider,
        "artifacts": dict(RUN_ARTIFACTS),
    }
