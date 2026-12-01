"""English script -> teacher's language, line by line, so the teacher can check it.

The translator never sees the teacher's original words, so its output is an honest
picture of what the English actually says, not a copy of what the teacher said.
"""

import json

from .models import Script
from .prompts import TRANSLATE_SYSTEM

BACK_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["n", "text"],
            },
        }
    },
    "required": ["lines"],
}


def back_translate(script: Script, llm) -> Script:
    lang = script.teacher_language
    if lang.lower() in ("english", "unknown"):
        return script
    payload = [{"n": l.n, "text": l.en} for l in script.lines]
    out = llm.ask(
        system=TRANSLATE_SYSTEM,
        content=f"Translate each line into {lang}.\n\n{json.dumps(payload, ensure_ascii=False, indent=1)}",
        tool_name="translations",
        tool_description=f"Return each line translated into {lang}.",
        schema=BACK_SCHEMA,
    )
    by_n = {item["n"]: item["text"].strip() for item in out["lines"]}
    lines = [l.model_copy(update={"back": by_n.get(l.n)}) for l in script.lines]
    return script.model_copy(update={"lines": lines})
