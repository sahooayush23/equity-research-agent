"""get_filings — latest 8-K / 10-Q / 10-K from SEC EDGAR.

Free, no API key. EDGAR's fair-access policy requires a User-Agent header
with contact info — set SEC_CONTACT_EMAIL in .env. EDGAR allows ~10
requests/second; one call here makes at most 5.
"""
import html
import re

import requests

from agent import config

TARGET_FORMS = ("8-K", "10-Q", "10-K")
TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
DOC_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"

MAX_FETCH_BYTES = 2_500_000  # 10-Ks can be 10MB+ of HTML; cap what we read
EXCERPT_CHARS = 1500

_ticker_cik_cache: dict[str, int] = {}


def _headers() -> dict:
    return {
        "User-Agent": f"equity-research-agent/1.0 ({config.SEC_CONTACT_EMAIL})",
        "Accept-Encoding": "gzip, deflate",
    }


def _cik_for(ticker: str) -> int | None:
    """Resolve ticker -> CIK using SEC's public mapping (cached per process)."""
    if not _ticker_cik_cache:
        resp = requests.get(TICKER_MAP_URL, headers=_headers(), timeout=20)
        resp.raise_for_status()
        for entry in resp.json().values():
            _ticker_cik_cache[entry["ticker"].upper()] = int(entry["cik_str"])
    return _ticker_cik_cache.get(ticker)


def _fetch_capped(url: str) -> str:
    """GET a filing document, reading at most MAX_FETCH_BYTES."""
    resp = requests.get(url, headers=_headers(), timeout=25, stream=True)
    resp.raise_for_status()
    chunks, size = [], 0
    for chunk in resp.iter_content(chunk_size=65536):
        chunks.append(chunk)
        size += len(chunk)
        if size >= MAX_FETCH_BYTES:
            break
    return b"".join(chunks).decode("utf-8", errors="ignore")


def _strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def _excerpt(text: str, form: str) -> str:
    """Key excerpt anchored to the meat of the filing.

    10-K/10-Q: the "Item 1A. Risk Factors" heading — last match wins
    because the first is usually the table of contents. 8-K: the first
    "Item N.NN" line, which skips the inline-XBRL cover-page junk and
    lands on the reported event itself.
    """
    if form.startswith("10"):
        matches = list(re.finditer(r"item\s*1a[.:\s—-]{0,4}risk\s*factors", text, re.I))
        if not matches:  # heading fell outside the capped read; loose fallback
            matches = list(re.finditer(r"risk\s*factors", text, re.I))[:2]
        if matches:
            start = matches[-1].start()
            return "…" + text[start : start + EXCERPT_CHARS] + "…"
    else:
        match = re.search(r"item\s+\d+\.\d+", text, re.I)
        if match:
            return "…" + text[match.start() : match.start() + EXCERPT_CHARS] + "…"
    return text[:EXCERPT_CHARS] + ("…" if len(text) > EXCERPT_CHARS else "")


def get_filings(ticker: str) -> dict:
    if "@" not in config.SEC_CONTACT_EMAIL:
        return {
            "error": (
                "SEC EDGAR requires a contact email in the User-Agent header. "
                "Set SEC_CONTACT_EMAIL=your@email.com in .env (free, no signup)."
            )
        }
    ticker = ticker.strip().upper()

    try:
        cik = _cik_for(ticker)
    except Exception as exc:
        return {"error": f"EDGAR ticker lookup failed: {exc}"}
    if cik is None:
        return {
            "error": f"'{ticker}' not found in SEC EDGAR (ETFs and many foreign issuers don't file)."
        }

    try:
        resp = requests.get(SUBMISSIONS_URL.format(cik=cik), headers=_headers(), timeout=20)
        resp.raise_for_status()
        subs = resp.json()
    except Exception as exc:
        return {"error": f"EDGAR submissions fetch failed for {ticker}: {exc}"}

    # "recent" is a column-oriented dict of parallel lists, newest first.
    recent = subs.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    docs = recent.get("primaryDocument", [])
    items = recent.get("items", [])

    found: dict[str, dict] = {}
    for i, form in enumerate(forms):
        if form not in TARGET_FORMS or form in found:
            continue
        url = DOC_URL.format(cik=cik, acc=accessions[i].replace("-", ""), doc=docs[i])
        entry = {"form": form, "filed": dates[i], "url": url}
        if form == "8-K" and i < len(items) and items[i]:
            entry["items"] = items[i]  # 8-K item numbers, e.g. "2.02,9.01"
        try:
            entry["excerpt"] = _excerpt(_strip_html(_fetch_capped(url)), form)
        except Exception as exc:
            entry["excerpt_error"] = f"could not fetch document text: {exc}"
        found[form] = entry
        if len(found) == len(TARGET_FORMS):
            break

    if not found:
        return {"error": f"No recent 8-K/10-Q/10-K filings found for {ticker}."}

    return {
        "ticker": ticker,
        "company": subs.get("name"),
        "cik": cik,
        "filings": [found[f] for f in TARGET_FORMS if f in found],
        "source": "SEC EDGAR (free, no key)",
    }
