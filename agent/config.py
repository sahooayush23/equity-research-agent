"""Central configuration.

All secrets load from .env via python-dotenv. Never hardcode keys here.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the project root (next to cli.py) so it works no matter
# which directory the app is launched from.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ── LLM providers ────────────────────────────────────────────────
# Primary: Google Gemini free tier (Google AI Studio, no credit card).
# Fallback: Groq free tier (no credit card). Toggle with LLM_PROVIDER.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()

# ── Optional data-source credentials (all free, no credit card) ──
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "").strip()

# SEC EDGAR needs no key, but its fair-access policy requires a
# User-Agent header with contact info (used by the Phase 2 filings tool).
SEC_CONTACT_EMAIL = os.getenv("SEC_CONTACT_EMAIL", "").strip()

REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID", "").strip()
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET", "").strip()
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "").strip()

# ── Agent behavior ───────────────────────────────────────────────
# Safety cap on LLM round-trips per research run. Each round-trip is one
# API request, so this also keeps us well inside free-tier rate limits.
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "10"))

# Flat annual risk-free rate used in the Black-Scholes delta calculation
# (options tool). Roughly the short-term T-bill yield; tune in .env.
RISK_FREE_RATE = float(os.getenv("RISK_FREE_RATE", "0.04"))

# Seconds to wait before retrying a provider once after a rate-limit error.
RATE_LIMIT_RETRY_DELAY = int(os.getenv("RATE_LIMIT_RETRY_DELAY", "10"))
