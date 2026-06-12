"""Streamlit UI — run with:  streamlit run app.py

Research-first flow: enter a ticker, the agent writes the report, then the
options engine runs on demand at the bottom using the agent's directional
call. Charts are built from the same free Yahoo data; the TradingView tab
uses TradingView's free public embed widget (no key, no cost).
"""
import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots

from agent.core import research
from agent.tools.options import get_options_chain
from agent.tools.price import rsi_series

# ── Palette / labels ─────────────────────────────────────────────
GREEN, RED, AMBER, BLUE, GRAY = "#00C805", "#FF5252", "#FFB020", "#3B82F6", "#8B949E"
PLOT_BG = "#11151C"
DIRECTION_STYLE = {"Bullish": (GREEN, "▲"), "Bearish": (RED, "▼"), "Neutral": (AMBER, "◆")}
RATING_COLOR = {
    "Strong Buy": GREEN, "Buy": GREEN, "Neutral": AMBER, "Sell": RED, "Strong Sell": RED,
}
WINDOW_CHOICES = [
    ("short", "Short-term · 1–4 weeks"),
    ("0dte", "0DTE · same-day expiry · EXTREME RISK"),
    ("3dte", "3DTE · within ~3 days · very high risk"),
    ("medium", "Medium · 1–3 months"),
    ("long", "LEAPS · 3+ months"),
]

st.set_page_config(page_title="AI Equity Research Terminal", page_icon="📈", layout="wide")

st.markdown(
    """
    <style>
      .block-container {padding-top: 2.2rem; max-width: 1240px;}
      div[data-testid="stMetric"] {
          background: #161B22; border: 1px solid #21262D;
          border-radius: 12px; padding: 14px 16px 10px 16px;
      }
      div[data-testid="stMetric"] label {color: #8B949E;}
      div[data-testid="stMetricValue"] {font-size: 1.45rem; font-weight: 700;}
      div[data-testid="stMetricDelta"] {font-size: 0.85rem;}
      .pill {padding: 8px 22px; border-radius: 999px; font-weight: 800;
             font-size: 1.35rem; display: inline-block; letter-spacing: -0.01em;}
      .panel-caption {color: #8B949E; font-size: 0.85rem;}
      .verdict-label {color: #8B949E; font-size: 0.8rem; text-transform: uppercase;
                      letter-spacing: 0.08em; margin-bottom: 0.55rem;}
      h1, h2, h3 {letter-spacing: -0.02em;}
    </style>
    """,
    unsafe_allow_html=True,
)


# ── Small helpers ────────────────────────────────────────────────
def _pill(text: str, color: str) -> str:
    return (
        f'<span class="pill" style="background:{color}1f;color:{color};'
        f'border:1px solid {color}55">{text}</span>'
    )


def _fmt_cap(n) -> str:
    if not n:
        return "—"
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if n >= div:
            return f"${n / div:.2f}{suffix}"
    return f"${n:,.0f}"


def _parse_verdicts(report: str) -> tuple[int | None, str | None, str | None]:
    """Best-effort pull of score / call / rating from the fixed template."""
    score = re.search(r"Sentiment score:\s*\**\s*(\d{1,3})", report)
    call = re.search(r"Directional call:\s*\**\s*(Bullish|Neutral|Bearish)", report, re.I)
    rating = re.search(r"Rating:\s*\**\s*(Strong Sell|Sell|Neutral|Buy|Strong Buy)", report, re.I)
    return (
        int(score.group(1)) if score else None,
        call.group(1).title() if call else None,
        rating.group(1).title() if rating else None,
    )


# ── Cached data fetchers (free Yahoo data, short TTLs) ───────────
@st.cache_data(ttl=300, show_spinner=False)
def _history(ticker: str) -> pd.DataFrame:
    df = yf.Ticker(ticker).history(period="1y", auto_adjust=True)
    if df.empty:
        return df
    df["SMA50"] = df["Close"].rolling(50).mean()
    df["SMA200"] = df["Close"].rolling(200).mean()
    df["RSI"] = rsi_series(df["Close"])
    return df


@st.cache_data(ttl=300, show_spinner=False)
def _benchmark(ticker: str) -> pd.DataFrame | None:
    """Ticker vs S&P 500 over 1y, both indexed to 100."""
    symbols = [ticker, "SPY"] if ticker != "SPY" else ["SPY"]
    data = yf.download(symbols, period="1y", auto_adjust=True, progress=False)
    close = data["Close"] if isinstance(data.columns, pd.MultiIndex) else data[["Close"]]
    close = close.dropna()
    if close.empty:
        return None
    return close / close.iloc[0] * 100


@st.cache_data(ttl=120, show_spinner=False)
def _chain_ladder(ticker: str, expiration: str, contract_type: str) -> pd.DataFrame:
    chain = yf.Ticker(ticker).option_chain(expiration)
    df = chain.calls if contract_type == "calls" else chain.puts
    return df[["strike", "volume", "openInterest"]].fillna(0)


# ── Chart builders ───────────────────────────────────────────────
def _dark_layout(fig: go.Figure, height: int, title: str | None = None) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor=PLOT_BG,
        margin=dict(l=10, r=10, t=46 if title else 16, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        font=dict(family="sans-serif"),
    )
    if title:  # never pass title=None: plotly.js renders it as "undefined"
        fig.update_layout(title=dict(text=title, font=dict(size=15)))
    return fig


def _price_fig(df: pd.DataFrame, ticker: str) -> go.Figure:
    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.03,
        row_heights=[0.6, 0.18, 0.22],
    )
    fig.add_trace(
        go.Candlestick(
            x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
            name=ticker, increasing_line_color=GREEN, decreasing_line_color=RED,
        ),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["SMA50"], name="SMA 50", line=dict(color=BLUE, width=1.3)),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["SMA200"], name="SMA 200", line=dict(color=AMBER, width=1.3)),
        row=1, col=1,
    )
    vol_colors = [GREEN if c >= o else RED for c, o in zip(df["Close"], df["Open"])]
    fig.add_trace(
        go.Bar(x=df.index, y=df["Volume"], name="Volume", marker_color=vol_colors, opacity=0.6),
        row=2, col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["RSI"], name="RSI 14", line=dict(color="#A78BFA", width=1.3)),
        row=3, col=1,
    )
    for level, color in ((70, RED), (30, GREEN)):
        fig.add_hline(y=level, row=3, col=1, line=dict(color=color, dash="dot", width=1))
    fig.update_yaxes(title_text="RSI", range=[0, 100], row=3, col=1)
    fig.update_xaxes(rangeslider_visible=False)
    return _dark_layout(fig, 640, f"{ticker} — 1-year daily · SMA 50/200 · volume · RSI(14)")


def _bench_fig(bench: pd.DataFrame, ticker: str) -> go.Figure:
    fig = go.Figure()
    if ticker in bench.columns:
        fig.add_trace(go.Scatter(x=bench.index, y=bench[ticker], name=ticker,
                                 line=dict(color=GREEN, width=2)))
    if "SPY" in bench.columns and ticker != "SPY":
        fig.add_trace(go.Scatter(x=bench.index, y=bench["SPY"], name="S&P 500 (SPY)",
                                 line=dict(color=GRAY, width=1.5, dash="dot")))
    fig.add_hline(y=100, line=dict(color="#30363D", width=1))
    return _dark_layout(fig, 320, "1-year performance vs S&P 500 (indexed to 100)")


def _gauge_fig(score: int) -> go.Figure:
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=score,
            number={"suffix": " /100", "font": {"size": 34}},
            gauge={
                "axis": {"range": [0, 100], "tickcolor": GRAY},
                "bar": {"color": "#E6EDF3", "thickness": 0.22},
                "borderwidth": 0,
                "steps": [
                    {"range": [0, 20], "color": "#DC2626"},
                    {"range": [20, 40], "color": "#F97316"},
                    {"range": [40, 60], "color": "#FACC15"},
                    {"range": [60, 80], "color": "#84CC16"},
                    {"range": [80, 100], "color": "#22C55E"},
                ],
            },
        )
    )
    fig.update_layout(
        height=190, margin=dict(l=24, r=24, t=18, b=6),
        paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#E6EDF3"),
    )
    return fig


def _ladder_fig(ladder: pd.DataFrame, spot: float, picks: list[float],
                expiration: str, side: str) -> go.Figure:
    near = ladder[(ladder["strike"] >= spot * 0.85) & (ladder["strike"] <= spot * 1.15)]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=near["strike"], y=near["openInterest"], name="Open interest",
                         marker_color=BLUE, opacity=0.75))
    fig.add_trace(go.Bar(x=near["strike"], y=near["volume"], name="Volume (today)",
                         marker_color="#A78BFA", opacity=0.75))
    fig.add_vline(x=spot, line=dict(color="#E6EDF3", dash="dash", width=1.5))
    for strike in picks:
        fig.add_vline(x=strike, line=dict(color=GREEN, width=2))
    fig.update_layout(barmode="group")
    fig.update_xaxes(title_text="Strike")
    return _dark_layout(
        fig, 340,
        f"{side.capitalize()} liquidity by strike — {expiration} "
        "(dashed = spot, green = recommended)",
    )


def _tradingview(ticker: str, height: int = 560) -> None:
    """TradingView's free public embed widget — no key, no cost."""
    st.iframe(
        f"""
        <div class="tradingview-widget-container" style="height:{height}px;width:100%">
          <div id="tv_chart" style="height:100%;width:100%"></div>
          <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
          <script type="text/javascript">
            new TradingView.widget({{
              "container_id": "tv_chart",
              "autosize": true,
              "symbol": "{ticker}",
              "interval": "D",
              "timezone": "America/New_York",
              "theme": "dark",
              "style": "1",
              "locale": "en",
              "withdateranges": true,
              "allow_symbol_change": false,
              "save_image": false
            }});
          </script>
        </div>
        """,
        height=height + 10,
    )
    st.caption("Live chart via TradingView's free embed widget.")


# ── Tab renderers ────────────────────────────────────────────────
def _render_metrics(price: dict) -> None:
    cols = st.columns(6)
    spot, d1 = price.get("price"), price.get("pct_change_1d")
    cols[0].metric("Price", f"${spot:,.2f}" if spot else "—",
                   f"{d1:+.2f}% today" if d1 is not None else None)
    cols[1].metric("Market cap", _fmt_cap(price.get("market_cap")))
    rsi = price.get("rsi_14")
    rsi_note = None
    if rsi is not None:
        rsi_note = "overbought" if rsi >= 70 else "oversold" if rsi <= 30 else "neutral zone"
    cols[2].metric("RSI (14)", rsi if rsi is not None else "—", rsi_note, delta_color="off")
    for i, key, label in ((3, "sma_50", "vs SMA 50"), (4, "sma_200", "vs SMA 200")):
        sma = price.get(key)
        if spot and sma:
            pct = (spot / sma - 1) * 100
            cols[i].metric(label, f"${sma:,.2f}", f"{pct:+.1f}%")
        else:
            cols[i].metric(label, "—")
    lo, hi = price.get("low_52w"), price.get("high_52w")
    if spot and lo and hi and hi > lo:
        pos = (spot - lo) / (hi - lo) * 100
        # No "$lo–$hi": a pair of $ signs makes st.metric render LaTeX math.
        cols[5].metric("52-week range ($)", f"{lo:,.0f} – {hi:,.0f}",
                       f"{pos:.0f}% of range", delta_color="off")
    else:
        cols[5].metric("52-week range ($)", "—")


def _render_verdicts(score: int | None, call: str | None, rating: str | None) -> None:
    c1, c2, c3 = st.columns([1, 1, 1.35])
    with c1, st.container(border=True):
        st.markdown('<div class="verdict-label">Analyst rating</div>', unsafe_allow_html=True)
        st.markdown(_pill(rating or "—", RATING_COLOR.get(rating, GRAY)), unsafe_allow_html=True)
        st.markdown('<div class="panel-caption">5-point scale: Strong Sell → Strong Buy</div>',
                    unsafe_allow_html=True)
    with c2, st.container(border=True):
        color, arrow = DIRECTION_STYLE.get(call, (GRAY, "•"))
        st.markdown('<div class="verdict-label">Directional call</div>', unsafe_allow_html=True)
        st.markdown(_pill(f"{arrow} {call or '—'}", color), unsafe_allow_html=True)
        st.markdown('<div class="panel-caption">Drives the options engine below</div>',
                    unsafe_allow_html=True)
    with c3, st.container(border=True):
        st.markdown('<div class="verdict-label">Sentiment score</div>', unsafe_allow_html=True)
        if score is not None:
            st.plotly_chart(_gauge_fig(score), config={"displayModeBar": False})
        else:
            st.markdown(_pill("—", GRAY), unsafe_allow_html=True)


def _render_news(artifacts: dict) -> None:
    articles = (artifacts.get("get_news") or {}).get("articles")
    if not articles:
        st.info("No news data available for this run.")
        return
    for a in articles:
        title = f"[{a['title']}]({a['url']})" if a.get("url") else a["title"]
        st.markdown(f"**{title}**")
        meta = " · ".join(str(x) for x in (a.get("publisher"), (a.get("published") or "")[:10]) if x)
        if meta:
            st.markdown(f'<span class="panel-caption">{meta}</span>', unsafe_allow_html=True)
        if a.get("summary"):
            st.write(a["summary"])
        st.markdown("")


def _render_filings(artifacts: dict) -> None:
    filings = (artifacts.get("get_filings") or {}).get("filings")
    if not filings:
        st.info("No SEC filings data for this run (ETFs and foreign issuers don't file with EDGAR).")
        return
    for f in filings:
        header = f"{f['form']} — filed {f['filed']}"
        if f.get("items"):
            header += f" · items {f['items']}"
        with st.expander(header, expanded=(f["form"] == "8-K")):
            if f.get("excerpt"):
                st.write(f["excerpt"])
            st.markdown(f"[Open full filing on SEC.gov]({f['url']})")


def _render_social(artifacts: dict) -> None:
    social = artifacts.get("get_social_sentiment") or {}
    data = social.get("stocktwits")
    if data:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Bullish posts", data["bullish"])
        c2.metric("Bearish posts", data["bearish"])
        c3.metric("Untagged", data["untagged"])
        pct = data.get("bullish_pct_of_tagged")
        c4.metric("Bullish % of tagged", f"{pct}%" if pct is not None else "—")
        st.markdown("")
        for post in data.get("recent_posts", []):
            tag = post["sentiment"]
            color = GREEN if tag == "Bullish" else RED if tag == "Bearish" else GRAY
            st.markdown(
                f'<span style="color:{color};font-weight:700">{tag}</span> '
                f'<span class="panel-caption">{post.get("created_at", "")}</span><br>{post["body"]}',
                unsafe_allow_html=True,
            )
            st.markdown("")
    else:
        reason = social.get("stocktwits_error") or social.get("error") or "no data returned"
        st.info(f"Social data unavailable: {reason}")
    if social.get("reddit_top_posts_this_week"):
        st.markdown("**Top Reddit posts this week**")
        for p in social["reddit_top_posts_this_week"]:
            st.markdown(f"- r/{p['subreddit']} · ⬆ {p['score']} · {p['title']}")
    st.caption("⚠️ Social sentiment is noisy, anonymous, and frequently wrong — weight it lightly.")


def _render_options_result(result: dict, ticker: str) -> None:
    if "error" in result:
        st.warning(result["error"])
        return
    for warning in result.get("risk_warnings", []):
        (st.error if "EXTREME" in warning else st.warning)(warning)

    recs = result.get("recommendations", [])
    if not recs:
        st.info("No contracts passed the liquidity filters in this window.")
        return

    df = pd.DataFrame(recs)
    df["implied_vol"] = df["implied_vol"].map(lambda v: f"{v:.1%}" if pd.notna(v) else "—")
    df["spread_pct"] = df["spread_pct"].map(lambda v: f"{v:.1%}")
    df = df[["type", "strike", "expiration", "premium_mid", "breakeven", "delta",
             "implied_vol", "volume", "open_interest", "spread_pct", "moneyness", "reason"]]
    df.columns = ["Type", "Strike", "Expiration", "Premium (mid)", "Breakeven", "Delta",
                  "IV", "Volume", "OI", "Spread", "Moneyness", "Why chosen"]
    st.dataframe(
        df, hide_index=True, width="stretch",
        column_config={
            "Strike": st.column_config.NumberColumn(format="$%.2f"),
            "Premium (mid)": st.column_config.NumberColumn(format="$%.2f"),
            "Breakeven": st.column_config.NumberColumn(format="$%.2f"),
        },
    )

    # Liquidity ladder around the recommended expiration.
    try:
        expiration = recs[0]["expiration"]
        ladder = _chain_ladder(ticker, expiration, result["contract_type"])
        picks = [r["strike"] for r in recs if r["expiration"] == expiration]
        st.plotly_chart(
            _ladder_fig(ladder, result["spot"], picks, expiration, result["contract_type"]),
            width="stretch", config={"displayModeBar": False},
        )
    except Exception:
        pass  # the ladder is decoration; never let it break the page

    with st.expander("Selection criteria & window details"):
        st.json({
            "spot": result["spot"],
            "expirations_considered": result["expirations_considered"],
            "next_earnings_date": result["next_earnings_date"],
            "median_iv_in_window": result["median_iv_in_window"],
            **result["selection_criteria"],
        })
    st.caption(f"⏱ {result['data_note']}")


# ── Page ─────────────────────────────────────────────────────────
if "res" not in st.session_state:
    st.session_state.res = None
if "opts" not in st.session_state:
    st.session_state.opts = None

st.markdown("# 📈 AI Equity Research Terminal")
st.caption(
    "Autonomous research agent on 100% free data — Yahoo Finance, SEC EDGAR, "
    "StockTwits — synthesized by a free LLM. **Not financial advice. Educational tool only.**"
)

with st.form("research_form", border=True):
    col_in, col_btn = st.columns([5, 1], vertical_alignment="center")
    ticker_input = col_in.text_input(
        "Ticker", placeholder="Enter a ticker — AAPL, NVDA, TSLA…",
        label_visibility="collapsed",
    )
    submitted = col_btn.form_submit_button("Research", type="primary", width="stretch")

if submitted:
    if not ticker_input.strip():
        st.error("Enter a ticker symbol first.")
        st.stop()
    ticker = ticker_input.strip().upper()
    with st.status(f"Agent researching {ticker}…", expanded=True) as status:
        try:
            result = research(ticker, log=status.write, options_window=None)
        except Exception as exc:
            status.update(label="Research failed", state="error")
            st.error(f"{exc}")
            st.stop()
        status.update(label=f"{ticker} research complete", state="complete", expanded=False)
    score, call, rating = _parse_verdicts(result["report"])
    st.session_state.res = {
        "ticker": ticker,
        "report": result["report"].replace(
            "Options analysis not requested.",
            "_Options run separately — see the **Options strategy** section below._",
        ),
        "artifacts": result["artifacts"],
        "provider": result["provider"],
        "score": score, "call": call, "rating": rating,
    }
    st.session_state.opts = None  # stale options belong to the previous ticker

res = st.session_state.res
if res:
    ticker = res["ticker"]
    st.markdown(f"## {ticker}")

    price_artifact = res["artifacts"].get("get_price_and_technicals") or {}
    if price_artifact and "error" not in price_artifact:
        _render_metrics(price_artifact)
        st.markdown("")

    _render_verdicts(res["score"], res["call"], res["rating"])

    tab_charts, tab_tv, tab_report, tab_news, tab_filings, tab_social = st.tabs(
        ["📊 Charts", "📺 TradingView", "📄 Full report", "📰 News", "🏛 Filings", "💬 Social"]
    )
    with tab_charts:
        hist = _history(ticker)
        if hist.empty:
            st.info("No price history available.")
        else:
            st.plotly_chart(_price_fig(hist, ticker), width="stretch")
            bench = _benchmark(ticker)
            if bench is not None:
                st.plotly_chart(_bench_fig(bench, ticker), width="stretch",
                                config={"displayModeBar": False})
    with tab_tv:
        _tradingview(ticker)
    with tab_report:
        st.markdown(res["report"])
        st.caption(f"Generated via {res['provider']}.")
    with tab_news:
        _render_news(res["artifacts"])
    with tab_filings:
        _render_filings(res["artifacts"])
    with tab_social:
        _render_social(res["artifacts"])

    # ── Options engine: on demand, after the research ────────────
    st.divider()
    st.markdown("## 🎯 Options strategy")
    call = res["call"]
    if call == "Neutral":
        st.info(
            f"The agent's directional call on **{ticker}** is **Neutral** — no clear "
            "directional options play. A decisive move through the 50-day average or a "
            "news catalyst could change that; re-run the research to refresh the call."
        )
    elif call not in ("Bullish", "Bearish"):
        st.warning("Couldn't parse a directional call from this report, so the options "
                   "engine is disabled for this run. Try researching again.")
    else:
        side = "calls" if call == "Bullish" else "puts"
        st.caption(
            f"The agent is **{call}** on {ticker}, so the engine screens **{side}** — "
            "liquidity-filtered, one near-the-money + one slightly OTM. Pick a timeframe."
        )
        with st.form("options_form", border=True):
            col_sel, col_go = st.columns([5, 1], vertical_alignment="center")
            window_choice = col_sel.selectbox(
                "Expiration window", WINDOW_CHOICES, format_func=lambda c: c[1],
                label_visibility="collapsed",
            )
            run_options = col_go.form_submit_button("Generate", type="primary", width="stretch")
        if run_options:
            with st.spinner(f"Screening {side} in the {window_choice[1]} window…"):
                st.session_state.opts = {
                    "window": window_choice[0],
                    "result": get_options_chain(ticker, window_choice[0], call.lower()),
                }
        if st.session_state.opts:
            _render_options_result(st.session_state.opts["result"], ticker)

    st.divider()
    st.caption("Not financial advice. Educational tool only. Market data via free, "
               "delayed sources — options quotes lag ~15 minutes.")
