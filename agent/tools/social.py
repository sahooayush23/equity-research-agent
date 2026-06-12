"""get_social_sentiment — StockTwits public API (free, no key), plus
optional Reddit via PRAW when free script-app credentials are in .env.

Either source can fail independently without killing the tool — whatever
data survives is returned, always with a noise caveat attached.
"""
import requests

from agent import config

STOCKTWITS_URL = "https://api.stocktwits.com/api/2/streams/symbol/{symbol}.json"
HEADERS = {"User-Agent": "equity-research-agent/1.0 (educational project)"}
MAX_POSTS = 10
CAVEAT = (
    "Social sentiment is noisy, anonymous, and frequently wrong — heavily "
    "skewed toward retail hype. Weight it lightly."
)


def _stocktwits(ticker: str) -> dict:
    resp = requests.get(STOCKTWITS_URL.format(symbol=ticker), headers=HEADERS, timeout=15)
    if resp.status_code == 404:
        raise LookupError(f"'{ticker}' not found on StockTwits")
    resp.raise_for_status()
    messages = resp.json().get("messages", [])[:30]

    bullish = bearish = untagged = 0
    posts = []
    for msg in messages:
        # Users can self-tag posts Bullish/Bearish; most leave them untagged.
        tag = ((msg.get("entities") or {}).get("sentiment") or {}).get("basic")
        if tag == "Bullish":
            bullish += 1
        elif tag == "Bearish":
            bearish += 1
        else:
            untagged += 1
        if len(posts) < MAX_POSTS:
            posts.append(
                {
                    "body": (msg.get("body") or "")[:280],
                    "sentiment": tag or "untagged",
                    "created_at": msg.get("created_at"),
                }
            )

    tagged = bullish + bearish
    return {
        "sample_size": len(messages),
        "bullish": bullish,
        "bearish": bearish,
        "untagged": untagged,
        "bullish_pct_of_tagged": round(bullish / tagged * 100, 1) if tagged else None,
        "recent_posts": posts,
    }


def _reddit(ticker: str) -> list[dict]:
    """Top posts mentioning the ticker this week. Only runs when free Reddit
    script-app creds are configured (see .env.example)."""
    import praw  # imported lazily so the dependency is only needed if used

    reddit = praw.Reddit(
        client_id=config.REDDIT_CLIENT_ID,
        client_secret=config.REDDIT_CLIENT_SECRET,
        user_agent=config.REDDIT_USER_AGENT,
        check_for_async=False,
    )
    reddit.read_only = True
    posts = []
    results = reddit.subreddit("stocks+wallstreetbets+investing").search(
        f'"{ticker}"', time_filter="week", sort="top", limit=5
    )
    for post in results:
        posts.append(
            {
                "title": post.title[:200],
                "subreddit": str(post.subreddit),
                "score": post.score,
                "num_comments": post.num_comments,
            }
        )
    return posts


def get_social_sentiment(ticker: str) -> dict:
    ticker = ticker.strip().upper()
    result: dict = {"ticker": ticker, "caveat": CAVEAT}

    try:
        result["stocktwits"] = _stocktwits(ticker)
    except Exception as exc:
        result["stocktwits_error"] = str(exc)

    if config.REDDIT_CLIENT_ID and config.REDDIT_CLIENT_SECRET and config.REDDIT_USER_AGENT:
        try:
            result["reddit_top_posts_this_week"] = _reddit(ticker)
        except Exception as exc:
            result["reddit_error"] = str(exc)

    if "stocktwits" not in result and "reddit_top_posts_this_week" not in result:
        return {"error": f"No social data available for {ticker}: {result.get('stocktwits_error', 'unknown error')}"}
    return result
