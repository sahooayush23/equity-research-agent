"""get_news — recent headlines via yfinance (free, no key).

If a free Finnhub key is present in .env, it is used as a secondary
source and the results are merged. Either source failing is non-fatal.
"""
import datetime as dt

import requests
import yfinance as yf

from agent import config

MAX_ARTICLES = 12
SUMMARY_CHARS = 400


def _normalize_yf_item(item: dict) -> dict | None:
    """yfinance has shipped two .news schemas (flat, and nested under
    'content'). Normalize both into one shape; drop items with no title."""
    content = item.get("content") if isinstance(item.get("content"), dict) else item

    title = content.get("title") or item.get("title")
    if not title:
        return None

    published = content.get("pubDate") or content.get("displayTime")
    if not published:
        epoch = item.get("providerPublishTime")
        if isinstance(epoch, (int, float)):
            published = dt.datetime.fromtimestamp(
                epoch, tz=dt.timezone.utc
            ).strftime("%Y-%m-%d %H:%M UTC")

    provider = content.get("provider")
    publisher = (
        provider.get("displayName")
        if isinstance(provider, dict)
        else item.get("publisher")
    )

    url = None
    for key in ("canonicalUrl", "clickThroughUrl"):
        candidate = content.get(key)
        if isinstance(candidate, dict) and candidate.get("url"):
            url = candidate["url"]
            break
    url = url or item.get("link")

    summary = content.get("summary") or content.get("description") or ""
    return {
        "title": title,
        "publisher": publisher,
        "published": published,
        "summary": summary[:SUMMARY_CHARS],
        "url": url,
    }


def _yfinance_news(ticker: str) -> list[dict]:
    items = yf.Ticker(ticker).news or []
    normalized = (_normalize_yf_item(item) for item in items)
    return [article for article in normalized if article][:MAX_ARTICLES]


def _finnhub_news(ticker: str) -> list[dict]:
    """Optional secondary source — only called when FINNHUB_API_KEY is set."""
    today = dt.date.today()
    resp = requests.get(
        "https://finnhub.io/api/v1/company-news",
        params={
            "symbol": ticker,
            "from": (today - dt.timedelta(days=7)).isoformat(),
            "to": today.isoformat(),
            "token": config.FINNHUB_API_KEY,
        },
        timeout=10,
    )
    resp.raise_for_status()
    articles = []
    for item in resp.json()[:8]:
        if not item.get("headline"):
            continue
        published = None
        if item.get("datetime"):
            published = dt.datetime.fromtimestamp(
                item["datetime"], tz=dt.timezone.utc
            ).strftime("%Y-%m-%d %H:%M UTC")
        articles.append(
            {
                "title": item["headline"],
                "publisher": item.get("source"),
                "published": published,
                "summary": (item.get("summary") or "")[:SUMMARY_CHARS],
                "url": item.get("url"),
            }
        )
    return articles


def get_news(ticker: str) -> dict:
    ticker = ticker.strip().upper()
    articles: list[dict] = []
    sources: list[str] = []
    errors: list[str] = []

    try:
        articles.extend(_yfinance_news(ticker))
        sources.append("yfinance")
    except Exception as exc:
        errors.append(f"yfinance news failed: {exc}")

    if config.FINNHUB_API_KEY:
        try:
            articles.extend(_finnhub_news(ticker))
            sources.append("finnhub")
        except Exception as exc:
            errors.append(f"finnhub news failed: {exc}")

    # De-duplicate by title across sources, keep first occurrence.
    seen: set[str] = set()
    unique = []
    for article in articles:
        key = article["title"].strip().lower()
        if key not in seen:
            seen.add(key)
            unique.append(article)

    if not unique:
        return {
            "error": (
                f"No news found for '{ticker}'."
                + (f" Source errors: {'; '.join(errors)}" if errors else "")
            )
        }

    result = {"ticker": ticker, "sources": sources, "articles": unique[:MAX_ARTICLES]}
    if errors:
        result["warnings"] = errors
    return result
