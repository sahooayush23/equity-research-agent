"""get_options_chain — filtered, ranked option contracts via yfinance.

Free, no API key. NOTE: Yahoo options data is DELAYED ~15 minutes and is
not suitable for live trading decisions — fine for an educational tool.

All filtering/ranking is deterministic Python with the thresholds below,
so the LLM presents the math instead of inventing it. Delta is hand-rolled
Black-Scholes (math.erf, no extra dependency) using Yahoo's implied vol
and a flat risk-free rate from config.
"""
import datetime as dt
import math

import pandas as pd
import yfinance as yf

from agent import config

# Expiration windows as (min_days, max_days, human label), calendar days
# from today. "short" starts at 4 so there's no dead zone after 3DTE.
WINDOWS = {
    "0dte": (0, 0, "0DTE (same-day expiry)"),
    "3dte": (0, 3, "3DTE (within ~3 days)"),
    "short": (4, 28, "Short-term (~1-4 weeks)"),
    "medium": (29, 92, "Medium (1-3 months)"),
    "long": (93, 730, "Long-term / LEAPS (3+ months)"),
}

# ── Transparent selection criteria ───────────────────────────────
MIN_VOLUME = 25            # skip contracts barely trading today
MIN_OPEN_INTEREST = 100    # skip contracts nobody holds
MAX_SPREAD_PCT = 0.15      # (ask - bid) / mid must be <= 15%
MIN_PREMIUM = 0.05         # ignore sub-5-cent lottery tickets
NTM_BAND = 0.03            # near-the-money: strike within ±3% of spot
OTM_BAND = (0.03, 0.10)    # slightly OTM: 3-10% beyond spot
ELEVATED_IV_ABS = 0.60     # flag IV above 60% outright...
ELEVATED_IV_REL = 1.25     # ...or 25% above the window's median IV
MAX_EXPIRATIONS = 2        # expirations fetched per window
# If nothing passes, retry once with these relaxed thresholds:
RELAXED = {"volume": 5, "oi": 25, "spread": 0.30}

SHORT_DATED_WARNING = (
    "EXTREME RISK — {label}: short-dated options can lose 100% of their "
    "value within hours to days. Time decay is brutal and one small adverse "
    "move can wipe out the entire premium. Educational illustration only."
)
IV_CRUSH_WARNING = (
    "EARNINGS / IV-CRUSH RISK: earnings are expected around {date}, inside "
    "this expiration window. Implied volatility typically collapses after "
    "the report, which can sink option prices even if the stock moves in "
    "your direction."
)
RELAXED_WARNING = (
    "Liquidity thresholds had to be relaxed to find any candidates — these "
    "contracts are thinly traded and their pricing may be stale/unreliable."
)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _bs_delta(spot: float, strike: float, t_years: float, iv: float | None,
              is_call: bool) -> float | None:
    """Black-Scholes delta: N(d1) for calls, N(d1)-1 for puts."""
    if not iv or min(spot, strike, t_years, iv) <= 0:
        return None
    d1 = (math.log(spot / strike) + (config.RISK_FREE_RATE + iv * iv / 2.0) * t_years) / (
        iv * math.sqrt(t_years)
    )
    return round(_norm_cdf(d1) if is_call else _norm_cdf(d1) - 1.0, 3)


def _spot_price(tk: yf.Ticker) -> float | None:
    try:
        price = tk.fast_info["lastPrice"]
        if price:
            return float(price)
    except Exception:
        pass
    try:
        hist = tk.history(period="5d")
        if not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception:
        pass
    return None


def _next_earnings_date(tk: yf.Ticker) -> dt.date | None:
    """Best-effort next earnings date from yfinance's calendar (free but
    flaky — never fatal). Yahoo sometimes reports a 2-date range; we take
    the earliest."""
    try:
        cal = tk.calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if dates:
            return min(d if isinstance(d, dt.date) else d.date() for d in dates)
    except Exception:
        pass
    return None


def _num(value, default=0.0) -> float:
    return default if value is None or pd.isna(value) else float(value)


def _contract_rows(df: pd.DataFrame, expiration: str, exp_date: dt.date,
                   spot: float) -> list[dict]:
    """Normalize one side of a chain into clean dicts; drop unquotable rows."""
    rows = []
    for rec in df.itertuples(index=False):
        bid, ask = _num(getattr(rec, "bid", None)), _num(getattr(rec, "ask", None))
        if bid <= 0 or ask <= 0 or ask < bid:
            continue  # no live two-sided quote -> can't trust pricing
        mid = round((bid + ask) / 2, 2)
        if mid < MIN_PREMIUM:
            continue
        iv = _num(getattr(rec, "impliedVolatility", None))
        rows.append(
            {
                "strike": float(rec.strike),
                "expiration": expiration,
                "exp_date": exp_date,
                "premium_mid": mid,
                "spread_pct": round((ask - bid) / mid, 4),
                "volume": int(_num(getattr(rec, "volume", None))),
                "open_interest": int(_num(getattr(rec, "openInterest", None))),
                # Yahoo reports near-zero IV on stale deep-ITM rows; treat as missing
                "implied_vol": round(iv, 4) if iv > 0.005 else None,
            }
        )
    return rows


def _bucket(row: dict, spot: float, is_call: bool) -> str | None:
    """Classify moneyness: 'near-the-money', 'slightly OTM', or None (skip)."""
    ratio = row["strike"] / spot
    if abs(ratio - 1) <= NTM_BAND:
        return "near-the-money"
    otm_amount = (ratio - 1) if is_call else (1 - ratio)
    if OTM_BAND[0] < otm_amount <= OTM_BAND[1]:
        return "slightly OTM"
    return None


def get_options_chain(ticker: str, expiration_window: str, direction: str) -> dict:
    ticker = ticker.strip().upper()
    window = str(expiration_window).strip().lower()
    direction = str(direction).strip().lower()

    if window not in WINDOWS:
        return {"error": f"Unknown expiration_window '{window}'. Use one of: {list(WINDOWS)}."}
    if direction not in ("bullish", "bearish"):
        return {
            "error": "direction must be 'bullish' or 'bearish'. With a neutral "
            "view there is no clear directional options play — don't recommend contracts."
        }

    lo, hi, label = WINDOWS[window]
    is_call = direction == "bullish"
    side = "call" if is_call else "put"

    try:
        tk = yf.Ticker(ticker)
        expirations = list(tk.options or [])
    except Exception as exc:
        return {"error": f"yfinance options request failed for '{ticker}': {exc}"}
    if not expirations:
        return {"error": f"'{ticker}' has no listed options on Yahoo Finance."}

    today = dt.date.today()
    dated = [(dt.date.fromisoformat(e), e) for e in expirations]
    in_window = [(d, e) for d, e in dated if lo <= (d - today).days <= hi]
    if len(in_window) > MAX_EXPIRATIONS:
        # Span the window (first + last expiry) rather than crowding its
        # near edge — matters for medium/long, and keeps the earnings
        # IV-crush check honest about what a window-length hold covers.
        in_window = [in_window[0], in_window[-1]]
    if not in_window:
        return {
            "error": (
                f"No option expirations for {ticker} within {label}. "
                f"Nearest available expirations: {[e for _, e in dated[:5]]}."
            )
        }

    spot = _spot_price(tk)
    if not spot:
        return {"error": f"Could not get a spot price for '{ticker}'."}

    rows, fetch_errors = [], []
    for exp_date, exp in in_window:
        try:
            chain = tk.option_chain(exp)
            df = chain.calls if is_call else chain.puts
            rows.extend(_contract_rows(df, exp, exp_date, spot))
        except Exception as exc:
            fetch_errors.append(f"{exp}: {exc}")
    if not rows:
        return {
            "error": f"No quotable {side}s found for {ticker} in {label}."
            + (f" Fetch errors: {'; '.join(fetch_errors)}" if fetch_errors else "")
        }

    def passes(r: dict, vol_min: int, oi_min: int, spread_max: float) -> bool:
        return (
            r["volume"] >= vol_min
            and r["open_interest"] >= oi_min
            and r["spread_pct"] <= spread_max
            and _bucket(r, spot, is_call) is not None
        )

    candidates = [r for r in rows if passes(r, MIN_VOLUME, MIN_OPEN_INTEREST, MAX_SPREAD_PCT)]
    relaxed = False
    if not candidates:
        candidates = [r for r in rows if passes(r, RELAXED["volume"], RELAXED["oi"], RELAXED["spread"])]
        relaxed = True
    if not candidates:
        return {
            "error": (
                f"No liquid {side}s for {ticker} in {label} — every contract in "
                "the moneyness range failed the volume/open-interest/spread checks."
            )
        }

    ivs = sorted(r["implied_vol"] for r in candidates if r["implied_vol"])
    median_iv = ivs[len(ivs) // 2] if ivs else None

    # Rank: most liquid wins, discounted by how wide its spread is.
    def score(r: dict) -> float:
        return (r["volume"] + r["open_interest"]) * (1 - min(r["spread_pct"], 0.5))

    now = dt.datetime.now()
    recommendations = []
    for bucket_name in ("near-the-money", "slightly OTM"):
        pool = [r for r in candidates if _bucket(r, spot, is_call) == bucket_name]
        if not pool:
            continue
        r = max(pool, key=score)
        # Years to expiry assuming a 16:00 close; floor of 1h avoids div-by-0 on 0DTE.
        t_years = max(
            (dt.datetime.combine(r["exp_date"], dt.time(16, 0)) - now).total_seconds()
            / (365 * 24 * 3600),
            1 / (365 * 24),
        )
        iv = r["implied_vol"]
        iv_elevated = bool(
            iv and (iv >= ELEVATED_IV_ABS or (median_iv and iv >= ELEVATED_IV_REL * median_iv))
        )
        reason = (
            f"Best {bucket_name} {side} by liquidity-vs-spread score "
            f"(volume {r['volume']:,}, OI {r['open_interest']:,}, "
            f"spread {r['spread_pct']:.1%})"
        ) + ("; CAUTION: elevated IV — you're paying up for volatility" if iv_elevated else "")
        recommendations.append(
            {
                "type": side,
                "strike": r["strike"],
                "expiration": r["expiration"],
                "premium_mid": r["premium_mid"],
                "breakeven": round(
                    r["strike"] + r["premium_mid"] if is_call else r["strike"] - r["premium_mid"], 2
                ),
                "delta": _bs_delta(spot, r["strike"], t_years, iv, is_call),
                "implied_vol": iv,
                "volume": r["volume"],
                "open_interest": r["open_interest"],
                "spread_pct": r["spread_pct"],
                "moneyness": bucket_name,
                "iv_elevated": iv_elevated,
                "reason": reason,
            }
        )

    risk_warnings = []
    if window in ("0dte", "3dte"):
        risk_warnings.append(SHORT_DATED_WARNING.format(label=label))
    earnings = _next_earnings_date(tk)
    last_exp = max(d for d, _ in in_window)
    if earnings and today <= earnings <= last_exp:
        risk_warnings.append(IV_CRUSH_WARNING.format(date=earnings.isoformat()))
    if relaxed:
        risk_warnings.append(RELAXED_WARNING)

    return {
        "ticker": ticker,
        "spot": round(spot, 2),
        "direction": direction,
        "contract_type": f"{side}s",
        "expiration_window": window,
        "window_label": label,
        "expirations_considered": [e for _, e in in_window],
        "next_earnings_date": earnings.isoformat() if earnings else None,
        "median_iv_in_window": median_iv,
        "recommendations": recommendations,
        "risk_warnings": risk_warnings,
        "selection_criteria": {
            "min_volume": RELAXED["volume"] if relaxed else MIN_VOLUME,
            "min_open_interest": RELAXED["oi"] if relaxed else MIN_OPEN_INTEREST,
            "max_spread_pct": RELAXED["spread"] if relaxed else MAX_SPREAD_PCT,
            "thresholds_relaxed": relaxed,
            "moneyness_buckets": "one near-the-money (±3% of spot) + one slightly OTM (3-10% beyond spot)",
            "ranking": "(volume + open interest) discounted by bid/ask spread width",
        },
        "data_note": "Yahoo Finance options data is delayed ~15 minutes — not real-time.",
    }
