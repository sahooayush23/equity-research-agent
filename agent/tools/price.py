"""get_price_and_technicals — price + technical indicators via yfinance.

Free, no API key. Indicators are computed with plain pandas so we don't
need an extra TA dependency.
"""
import pandas as pd
import yfinance as yf


def rsi_series(close: pd.Series, period: int = 14) -> pd.Series:
    """RSI with Wilder's smoothing, as a full series (the UI charts use
    this too, so tool numbers and chart lines always agree)."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss  # 0-loss days -> inf -> RSI saturates at 100
    return 100 - (100 / (1 + rs))


def _rsi(close: pd.Series, period: int = 14) -> float | None:
    if len(close) < period + 1:
        return None
    value = rsi_series(close, period).iloc[-1]
    return None if pd.isna(value) else round(float(value), 1)


def _pct_change(close: pd.Series, bars_back: int) -> float | None:
    """% change from `bars_back` trading days ago to the latest close."""
    if len(close) <= bars_back:
        return None
    then = float(close.iloc[-1 - bars_back])
    return round((float(close.iloc[-1]) / then - 1) * 100, 2) if then else None


def get_price_and_technicals(ticker: str) -> dict:
    ticker = ticker.strip().upper()
    try:
        tk = yf.Ticker(ticker)
        hist = tk.history(period="1y", auto_adjust=True)
    except Exception as exc:
        return {"error": f"yfinance request failed for '{ticker}': {exc}"}

    if hist is None or hist.empty:
        return {
            "error": (
                f"No price data found for '{ticker}'. It may be an invalid "
                "symbol, delisted, or Yahoo Finance may be rate-limiting."
            )
        }

    close = hist["Close"]
    last = float(close.iloc[-1])

    # Year-to-date change, measured from the first trading day of this year.
    ytd = close[close.index.year == close.index[-1].year]
    pct_ytd = round((last / float(ytd.iloc[0]) - 1) * 100, 2) if len(ytd) > 1 else None

    volume = hist["Volume"]
    avg_vol_30d = float(volume.tail(30).mean()) if len(volume) else None

    result = {
        "ticker": ticker,
        "as_of": hist.index[-1].date().isoformat(),
        "price": round(last, 2),
        "pct_change_1d": _pct_change(close, 1),
        "pct_change_1w": _pct_change(close, 5),
        "pct_change_1m": _pct_change(close, 21),
        "pct_change_ytd": pct_ytd,
        "sma_50": round(float(close.tail(50).mean()), 2) if len(close) >= 50 else None,
        "sma_200": round(float(close.tail(200).mean()), 2) if len(close) >= 200 else None,
        "rsi_14": _rsi(close),
        "volume_last_day": int(volume.iloc[-1]) if len(volume) else None,
        "avg_volume_30d": int(avg_vol_30d) if avg_vol_30d else None,
        "high_52w": round(float(close.max()), 2),
        "low_52w": round(float(close.min()), 2),
    }

    # Nice-to-have context; fast_info is occasionally flaky, so never fatal.
    try:
        fi = tk.fast_info
        result["market_cap"] = int(fi["marketCap"]) if fi["marketCap"] else None
        result["currency"] = fi["currency"]
    except Exception:
        pass

    return result
