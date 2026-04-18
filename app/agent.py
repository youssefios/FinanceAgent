"""Claude-powered finance agent for Saftainability.

Streams text deltas, tool-use events, and tool results as JSON lines
(newline-delimited JSON over SSE / chunked HTTP). The frontend reads
these to render incremental output, tool calls, and final answers.
"""
from __future__ import annotations

import json
import os
from datetime import date
from typing import Any, Iterator

import anthropic

from .qbo import QBOClient
from .tools import TOOL_SCHEMAS, build_tool_handlers

MODEL = "claude-opus-4-7"
MAX_TOKENS = 64000  # streaming, so large is fine
MAX_ITERATIONS = 10


def _system_prompt(company: str) -> str:
    return (
        f"You are the finance operations agent for {company}, a sustainability-focused "
        "company. You help the team understand their books, categorize transactions, "
        "produce reports, and forecast cash.\n\n"
        f"Today's date is {date.today().isoformat()}. The company's books live in "
        "QuickBooks Online and you access them through tools.\n\n"
        "Rules:\n"
        "- When the user asks about numbers, always call a tool — never make up figures.\n"
        "- For 'this month', 'last quarter', 'YTD', etc., compute the exact date range "
        "  and pass YYYY-MM-DD to the tool.\n"
        "- When presenting money, use USD and round to the nearest dollar unless the "
        "  user asks for cents.\n"
        "- When categorizing, rely on `suggest_categorization` for rule-based picks, "
        "  then flag low-confidence ones for human review.\n"
        "- For forecasts, show both the projection and its assumptions (trend, stdev, "
        "  starting cash). Call out runway if cash is trending down.\n"
        "- Be concise. Prefer tables and short paragraphs over walls of text."
    )


def run_agent_stream(
    user_message: str,
    history: list[dict[str, Any]],
    company: str,
) -> Iterator[str]:
    """Yield newline-delimited JSON events.

    Event types:
      - {"type": "text", "delta": "..."}
      - {"type": "tool_use", "name": "...", "input": {...}}
      - {"type": "tool_result", "name": "...", "result": "..."}
      - {"type": "done"}
      - {"type": "error", "message": "..."}
    """
    client = anthropic.Anthropic()
    qbo = QBOClient.from_env()
    handlers = build_tool_handlers(qbo)

    messages = list(history) + [{"role": "user", "content": user_message}]

    try:
        for _ in range(MAX_ITERATIONS):
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=_system_prompt(company),
                tools=TOOL_SCHEMAS,
                messages=messages,
            ) as stream:
                for event in stream:
                    if (
                        event.type == "content_block_delta"
                        and event.delta.type == "text_delta"
                    ):
                        yield _emit("text", delta=event.delta.text)

                response = stream.get_final_message()

            # Surface any tool_use blocks and their inputs
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            for tu in tool_uses:
                yield _emit("tool_use", name=tu.name, input=tu.input)

            if response.stop_reason == "end_turn":
                yield _emit("done")
                return

            if response.stop_reason != "tool_use":
                yield _emit("error", message=f"Unexpected stop_reason: {response.stop_reason}")
                return

            messages.append({"role": "assistant", "content": response.content})

            tool_results = []
            for tu in tool_uses:
                handler = handlers.get(tu.name)
                if handler is None:
                    result = json.dumps({"error": f"unknown tool {tu.name}"})
                    is_error = True
                else:
                    try:
                        result = handler(**(tu.input or {}))
                        is_error = False
                    except Exception as e:  # noqa: BLE001
                        result = json.dumps({"error": str(e)})
                        is_error = True
                yield _emit("tool_result", name=tu.name, result=result)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result,
                    "is_error": is_error,
                })

            messages.append({"role": "user", "content": tool_results})

        yield _emit("error", message="Max iterations reached")
    except anthropic.APIError as e:
        yield _emit("error", message=f"API error: {e.message}")
    except Exception as e:  # noqa: BLE001
        yield _emit("error", message=f"{type(e).__name__}: {e}")


def _emit(event_type: str, **payload: Any) -> str:
    return json.dumps({"type": event_type, **payload}) + "\n"
