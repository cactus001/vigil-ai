"""
Shared Groq client with automatic retry on rate-limit errors.

Wraps client.chat.completions.create() with exponential backoff so agents
never crash on transient 429s. Falls back to a smaller model if the primary
model is rate-limited after MAX_RETRIES attempts.
"""
from __future__ import annotations

import os
import time
import re

from groq import Groq, RateLimitError, BadRequestError

PRIMARY_MODEL = "llama-3.3-70b-versatile"
FALLBACK_MODEL = "llama-3.1-8b-instant"   # higher TPM limit, lower quality

MAX_RETRIES = 3
BASE_DELAY  = 2   # seconds — doubles each retry


def _parse_retry_after(error_msg: str) -> float | None:
    """Extract suggested wait time from Groq error message."""
    m = re.search(r"try again in ([0-9]+(?:\.[0-9]+)?)([smh])", str(error_msg))
    if not m:
        return None
    value, unit = float(m.group(1)), m.group(2)
    return value if unit == "s" else value * 60 if unit == "m" else value * 3600


def chat_with_retry(
    messages: list[dict],
    tools: list[dict] | None = None,
    tool_choice: str = "auto",
    max_tokens: int = 1024,
    model: str = PRIMARY_MODEL,
) -> object:
    """
    Drop-in replacement for client.chat.completions.create().
    Retries on RateLimitError with exponential backoff, then falls back to
    FALLBACK_MODEL if the primary is exhausted.
    """
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    current_model = model
    delay = BASE_DELAY

    for attempt in range(MAX_RETRIES + 1):
        try:
            kwargs: dict = dict(
                model=current_model,
                messages=messages,
                max_tokens=max_tokens,
            )
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = tool_choice

            return client.chat.completions.create(**kwargs)

        except RateLimitError as e:
            suggested = _parse_retry_after(str(e))
            wait = min(suggested or delay, 8)   # cap individual waits at 8s

            if attempt < MAX_RETRIES:
                print(f"  [groq] Rate limit on {current_model}. Waiting {wait:.0f}s (attempt {attempt+1}/{MAX_RETRIES})…")
                time.sleep(wait)
                delay = min(delay * 2, 60)  # exponential backoff, cap at 60s

                # After first retry, switch to the fallback model
                if attempt >= 1 and current_model == PRIMARY_MODEL:
                    print(f"  [groq] Switching to fallback model {FALLBACK_MODEL}")
                    current_model = FALLBACK_MODEL
            else:
                # All retries exhausted — re-raise so the agent handles it
                raise

        except BadRequestError:
            # Don't retry bad requests — the agent's error-correction loop handles these
            raise

    # Should never reach here
    raise RuntimeError("chat_with_retry: exhausted retries without returning")
