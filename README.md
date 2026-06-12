# 📈 AI Equity Research Terminal

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Cost](https://img.shields.io/badge/cost-100%25%20free-brightgreen)

An autonomous AI agent that researches any stock ticker for you. Type a
ticker and the agent gathers **price & technicals, news, SEC filings, and
social sentiment**, reasons across all of it with a free LLM, and produces:

- 🎯 a **sentiment score** (0–100) with reasoning
- 📊 a **directional call** — Bullish / Neutral / Bearish
- ⭐ a **5-point rating** — Strong Sell → Strong Buy
- 🐂 bull case / 🐻 bear case / key risks pulled from real 10-K & 10-Q filings
- 🎰 on-demand **options contract recommendations** (liquidity-filtered,
  with delta, breakeven, IV, and built-in risk warnings)

All wrapped in a dark trading-terminal UI with interactive charts and an
embedded TradingView panel.

> ⚠️ **Not financial advice. Educational tool only.** Market data comes
> from free, delayed sources (options quotes lag ~15 minutes). Never use
> this for real trading decisions.

**100% free to run.** No paid APIs, no credit card anywhere. Every key
loads from a local `.env` file that never leaves your machine.

---

## What it looks like

- **Search → report:** metric cards (price, market cap, RSI, moving
  averages, 52-week range), rating/call/score verdict cards with a
  sentiment gauge, and six tabs: interactive charts (candlestick + SMA 50/200,
  volume, RSI), a live TradingView chart, the full markdown report, news,
  SEC filings with risk-factor excerpts, and social sentiment.
- **Then options, on demand:** after the research is out, pick an
  expiration window (0DTE → LEAPS) and the engine screens the chain in the
  direction of the agent's call — bullish → calls, bearish → puts,
  neutral → it tells you there's no clear play.

## Quick start

Requires **Python 3.11+** ([download](https://www.python.org/downloads/)).

```bash
# 1. Clone and enter the project
git clone https://github.com/YOUR-USERNAME/equity-research-agent.git
cd equity-research-agent

# 2. Create a virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Create your .env from the template
cp .env.example .env               # Windows: copy .env.example .env
```

### Get your free LLM key (pick one, or both)

| Provider | Model | Where | Notes |
|---|---|---|---|
| **Groq** | `llama-3.3-70b-versatile` | [console.groq.com](https://console.groq.com) → API Keys | Free, fast, no credit card |
| **Google Gemini** | `gemini-2.0-flash` | [aistudio.google.com](https://aistudio.google.com) → Get API key | Free, no credit card |

Open `.env` in any text editor and:

1. Paste your key into `GROQ_API_KEY=` and/or `GEMINI_API_KEY=`
2. Set `LLM_PROVIDER=groq` or `LLM_PROVIDER=gemini` (whichever key you have)
3. Set `SEC_CONTACT_EMAIL=` to your real email — SEC EDGAR's fair-access
   policy requires contact info in the User-Agent header, and the filings
   tool won't run without it (no signup needed, it's just a header)

If both keys are set, a rate limit on one provider automatically falls
back to the other — handy because free tiers are flaky.

### Run it

**Web UI** (recommended):

```bash
streamlit run app.py
```

**CLI:**

```bash
python cli.py AAPL                  # research + short-term options window
python cli.py AAPL --window 0dte    # same-day expiry (extreme-risk warning)
python cli.py AAPL --window none    # research report only
python cli.py NVDA --provider groq -o nvda_report.md
```

CLI status goes to stderr and the report to stdout, so
`python cli.py AAPL > report.md` captures a clean report.

## How it works

```
ticker ──> agent loop ──> free LLM (Groq / Gemini) decides which tools to call
              │  ▲                       │
              ▼  │                       ▼
        tool results <─── get_price_and_technicals  (yfinance, no key)
                          get_news                  (yfinance, no key)
                          get_filings               (SEC EDGAR, no key)
                          get_social_sentiment      (StockTwits, no key)
                          get_options_chain         (yfinance, no key, ~15 min delay)
              │
              ▼
   report: score · directional call · rating · bull/bear · risks · options
```

The LLM runs in a **tool-calling loop**: it requests tools, the results are
fed back, and it keeps going until it has enough to write the report. The
agent is instructed to never invent data — anything a tool didn't return is
reported as unavailable, and the "Not financial advice" footer is enforced
in code, not left to the model.

## The options engine

Contract selection is **deterministic Python, not LLM guesswork** — the
tool filters and ranks, the LLM (or the UI) only presents. Criteria live as
constants at the top of [`agent/tools/options.py`](agent/tools/options.py):

- **Liquidity:** volume ≥ 25 and open interest ≥ 100 (relaxed once, with a
  warning, if nothing qualifies)
- **Tight market:** bid/ask spread ≤ 15% of mid; no live two-sided quote → dropped
- **Moneyness spread:** one near-the-money pick (±3% of spot) and one
  slightly-OTM pick (3–10% beyond spot)
- **Ranking:** (volume + open interest), discounted by spread width
- **Greeks:** Black-Scholes delta computed by hand from Yahoo's implied vol
  (risk-free rate configurable via `RISK_FREE_RATE` in `.env`)

**Built-in risk flags:** an extreme-risk warning on every 0DTE/3DTE run, an
**earnings IV-crush flag** when an earnings date falls inside the
expiration window, and elevated-IV flags (≥60% absolute or ≥1.25× the
window median).

| Window | Meaning |
|---|---|
| `0dte` | Same-day expiry — **EXTREME risk, can go to zero in hours** |
| `3dte` | Within ~3 days — very high risk |
| `short` | ~1–4 weeks |
| `medium` | 1–3 months |
| `long` | 3+ months (LEAPS) |

## Project structure

```
app.py                   Streamlit UI (charts, TradingView embed, on-demand options)
cli.py                   CLI entry point
agent/config.py          .env loading, provider toggle, limits
agent/prompts.py         system prompt + report template + anti-hallucination rules
agent/core.py            research(ticker) orchestrator
agent/llm.py             Gemini/Groq tool-calling loops + rate-limit fallback
agent/tools/__init__.py  tool registry + per-run artifact capture
agent/tools/price.py     price, SMA 50/200, RSI(14), volume, 52-week range
agent/tools/news.py      headlines via yfinance (+ optional Finnhub)
agent/tools/filings.py   8-K / 10-Q / 10-K from SEC EDGAR with key excerpts
agent/tools/social.py    StockTwits tally (+ optional Reddit via PRAW)
agent/tools/options.py   options chain screening + Black-Scholes delta
.streamlit/config.toml   dark terminal theme
.env.example             every key documented, with where to get each one free
```

**Adding a tool:** write a function in `agent/tools/` that returns a plain
dict (`{"error": ...}` on failure), register its JSON schema and function in
`agent/tools/__init__.py`, done — the agent loop picks it up automatically.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `All LLM providers failed ... no API key set` | Your `.env` is missing or empty. It must sit in the project root (next to `cli.py`) and contain a real key. |
| `429` / rate-limit errors | Free-tier limit hit. The agent retries once and falls back to the other provider if its key is set. Otherwise wait a minute. |
| Filings tool asks for `SEC_CONTACT_EMAIL` | Put your email in `.env` — EDGAR requires contact info in the User-Agent. |
| `No option expirations ... within <window>` | That ticker has no expiries in the window (0DTE only exists on SPY/QQQ-tier tickers, on trading days). The error lists the nearest available. |
| `No liquid calls/puts ...` | Every contract failed the volume/OI/spread screens — common on small caps. Try a longer window. |
| Social tab says unavailable | StockTwits blocks some networks (VPNs, datacenters). The agent reports the gap honestly and moves on. |
| `No price data found for 'XYZ'` | Wrong/delisted symbol or Yahoo throttling. Non-US listings need suffixes (e.g. `SAP.DE`). |

## Roadmap

- ✅ Research agent: price/technicals, news, EDGAR filings, StockTwits
- ✅ Directional call + 5-point rating
- ✅ Options engine with risk flags (0DTE warning, IV crush, elevated IV)
- ✅ Terminal UI: Plotly charts, TradingView embed, on-demand options
- ⬜ Chart vision (matplotlib chart → Gemini vision read)
- ⬜ Conversational follow-up mode ("why is it down today?")

## License

[MIT](LICENSE) — free to use, modify, and share.

---

**Not financial advice. Educational tool only.** Data is delayed and may be
wrong; LLMs make mistakes; options can go to zero. This project is for
learning how AI agents work, not for trading.
