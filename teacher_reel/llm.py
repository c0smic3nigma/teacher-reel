"""A thin wrapper around the Claude API that always returns structured JSON.

Every step asks Claude to answer by calling one tool whose input schema is the
shape we want back. Some models don't allow forcing a specific tool, so we offer
the tool, tell Claude it must use it, and fall back to reading JSON from plain
text if it answers that way. Tests swap this class for a fake with the same `ask` method.
"""

import json
import re
from typing import Any

import anthropic


def _json_from_text(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of a text answer (with or without ``` fences)."""
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    candidate = m.group(1) if m else text[text.find("{") : text.rfind("}") + 1]
    if not candidate:
        return None
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


class ClaudeLLM:
    def __init__(self, api_key: str, model: str):
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is missing. Add it to your .env file.")
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def ask(
        self,
        system: str,
        content: list[dict[str, Any]] | str,
        tool_name: str,
        tool_description: str,
        schema: dict[str, Any],
        max_tokens: int = 4000,
    ) -> dict[str, Any]:
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        system = (
            f"{system}\n\nGive your answer ONLY by calling the {tool_name} tool, exactly once. "
            "Do not write the answer as plain text."
        )
        messages = [{"role": "user", "content": content}]
        tools = [{"name": tool_name, "description": tool_description, "input_schema": schema}]

        for attempt in range(2):
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                tools=tools,
                tool_choice={"type": "auto"},
                messages=messages,
            )
            for block in resp.content:
                if block.type == "tool_use" and block.name == tool_name:
                    return block.input
            text = "".join(b.text for b in resp.content if b.type == "text")
            parsed = _json_from_text(text)
            if parsed is not None:
                return parsed
            # One reminder, then give up.
            messages = messages + [
                {"role": "assistant", "content": text or "(no answer)"},
                {"role": "user", "content": f"Please answer by calling the {tool_name} tool now."},
            ]
        raise RuntimeError(f"Claude did not return a {tool_name} result (stop_reason={resp.stop_reason}).")
