#!/usr/bin/env python3
"""CLI entry point.

    python cli.py AAPL
    python cli.py AAPL --window 0dte
    python cli.py NVDA --provider groq -o nvda_report.md

Status messages go to stderr; the report itself goes to stdout, so you can
pipe or redirect it cleanly.
"""
import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "AI equity research agent — gathers free market data, makes a "
            "directional call with a rating, and recommends option contracts. "
            "Educational tool, not financial advice."
        )
    )
    parser.add_argument("ticker", help="Stock ticker symbol, e.g. AAPL")
    parser.add_argument(
        "-w",
        "--window",
        choices=["0dte", "3dte", "short", "medium", "long", "none"],
        default="short",
        help=(
            "Options expiration window: 0dte=same-day, 3dte=~3 days, "
            "short=1-4 weeks (default), medium=1-3 months, long=LEAPS 3+ "
            "months, none=skip options analysis"
        ),
    )
    parser.add_argument(
        "--provider",
        choices=["gemini", "groq"],
        help="Override LLM_PROVIDER from .env for this run",
    )
    parser.add_argument(
        "-o", "--output", metavar="FILE", help="Also save the report to a markdown file"
    )
    args = parser.parse_args()

    # Import after argparse so `--help` works even before deps are installed.
    from agent import config
    from agent.core import research

    if args.provider:
        config.LLM_PROVIDER = args.provider

    log = lambda msg: print(msg, file=sys.stderr)  # noqa: E731

    try:
        result = research(args.ticker, log=log, options_window=args.window)
    except Exception as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        sys.exit(1)

    print("\n" + result["report"] + "\n")
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(result["report"] + "\n")
        log(f"Saved report to {args.output}")


if __name__ == "__main__":
    main()
