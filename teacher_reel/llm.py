"""A thin wrapper around the Claude API that always returns structured JSON.

Every step asks Claude to answer by calling one tool whose input schema is the
shape we want back. That gives us validated JSON instead of free text.
Tests swap this class for a fake with the same `ask` method.
"""

from typing import Any

import anthropic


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
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            tools=[{"name": tool_name, "description": tool_description, "input_schema": schema}],
            tool_choice={"type": "tool", "name": tool_name},
            messages=[{"role": "user", "content": content}],
        )
        for block in resp.content:
            if block.type == "tool_use" and block.name == tool_name:
                return block.input
        raise RuntimeError(f"Claude did not return a {tool_name} result (stop_reason={resp.stop_reason}).")
