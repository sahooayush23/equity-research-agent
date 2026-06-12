"""LLM layer: a tool-calling agent loop with two interchangeable providers.

- Gemini (gemini-2.0-flash) via the google-genai SDK — primary, free tier.
- Groq (llama-3.3-70b-versatile) via the groq SDK — fallback, free tier.

Each provider implements the same contract: take a system prompt + user
prompt, let the model call tools from the registry until it stops asking
for tools, then return the final text. `run_agent` handles provider
ordering, one retry on rate limits, and automatic fallback — free tiers
are flaky, so a 429 on one provider just moves the run to the other.
"""
import json
import time

from agent import config
from agent.tools import TOOL_SPECS, execute_tool


class LLMError(RuntimeError):
    """Raised when no provider could produce a report."""


def _is_rate_limit(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        marker in text
        for marker in ("429", "rate limit", "rate_limit", "resource_exhausted", "quota")
    )


def _summarize_args(args: dict) -> str:
    return json.dumps(args, default=str)


# ── Gemini (primary) ─────────────────────────────────────────────


def run_gemini(system_prompt: str, user_prompt: str, log=print) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    gen_config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[types.Tool(function_declarations=TOOL_SPECS)],
        temperature=0.3,
    )
    contents = [types.Content(role="user", parts=[types.Part(text=user_prompt)])]

    for _ in range(config.MAX_AGENT_STEPS):
        response = client.models.generate_content(
            model=config.GEMINI_MODEL, contents=contents, config=gen_config
        )
        if not response.candidates or response.candidates[0].content is None:
            raise LLMError("Gemini returned an empty response (possibly blocked).")

        model_turn = response.candidates[0].content
        calls = [p.function_call for p in (model_turn.parts or []) if p.function_call]
        if not calls:
            text = response.text or ""
            if not text.strip():
                raise LLMError("Gemini finished without producing report text.")
            return text

        # Execute every tool the model asked for, then hand results back.
        contents.append(model_turn)
        result_parts = []
        for call in calls:
            args = dict(call.args or {})
            log(f"  tool: {call.name}({_summarize_args(args)})")
            result = execute_tool(call.name, args)
            result_parts.append(
                types.Part.from_function_response(
                    name=call.name, response={"result": result}
                )
            )
        contents.append(types.Content(role="user", parts=result_parts))

    raise LLMError(
        f"Gemini agent loop hit MAX_AGENT_STEPS ({config.MAX_AGENT_STEPS}) "
        "without finishing the report."
    )


# ── Groq (fallback) ──────────────────────────────────────────────


def run_groq(system_prompt: str, user_prompt: str, log=print) -> str:
    from groq import Groq

    client = Groq(api_key=config.GROQ_API_KEY)
    # Groq uses the OpenAI tools format; wrap our registry specs.
    tools = [{"type": "function", "function": spec} for spec in TOOL_SPECS]
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    for _ in range(config.MAX_AGENT_STEPS):
        response = client.chat.completions.create(
            model=config.GROQ_MODEL,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.3,
        )
        msg = response.choices[0].message
        if not msg.tool_calls:
            if not (msg.content or "").strip():
                raise LLMError("Groq finished without producing report text.")
            return msg.content

        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ],
            }
        )
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            log(f"  tool: {tc.function.name}({_summarize_args(args)})")
            result = execute_tool(tc.function.name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, default=str),
                }
            )

    raise LLMError(
        f"Groq agent loop hit MAX_AGENT_STEPS ({config.MAX_AGENT_STEPS}) "
        "without finishing the report."
    )


# ── Orchestration: ordering, retry, fallback ─────────────────────

_PROVIDERS = {"gemini": run_gemini, "groq": run_groq}


def _api_key_for(name: str) -> str:
    return config.GEMINI_API_KEY if name == "gemini" else config.GROQ_API_KEY


def run_agent(system_prompt: str, user_prompt: str, log=print) -> tuple[str, str]:
    """Run the research loop. Returns (report_text, provider_used).

    Tries the configured primary provider first; on a rate limit, waits
    once and retries, then falls back to the other provider. A fallback
    restarts the loop from scratch (tool data is re-fetched), which is
    fine because the tools are free and fast.
    """
    primary = config.LLM_PROVIDER if config.LLM_PROVIDER in _PROVIDERS else "gemini"
    order = [primary] + [p for p in _PROVIDERS if p != primary]

    failures = []
    for name in order:
        if not _api_key_for(name):
            failures.append(f"{name}: no API key set in .env")
            continue

        for attempt in (1, 2):
            try:
                log(f"-> Running agent on {name} ({_model_for(name)})...")
                return _PROVIDERS[name](system_prompt, user_prompt, log=log), name
            except Exception as exc:  # noqa: BLE001 — classify and move on
                if _is_rate_limit(exc) and attempt == 1:
                    log(
                        f"   {name} rate-limited; retrying in "
                        f"{config.RATE_LIMIT_RETRY_DELAY}s..."
                    )
                    time.sleep(config.RATE_LIMIT_RETRY_DELAY)
                    continue
                failures.append(f"{name}: {exc}")
                log(f"   {name} failed ({exc}); trying next provider...")
                break

    raise LLMError(
        "All LLM providers failed.\n  - "
        + "\n  - ".join(failures)
        + "\nCheck your .env (see .env.example) — you need GEMINI_API_KEY "
        "and/or GROQ_API_KEY. Both are free with no credit card."
    )


def _model_for(name: str) -> str:
    return config.GEMINI_MODEL if name == "gemini" else config.GROQ_MODEL
