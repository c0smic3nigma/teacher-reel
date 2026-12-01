"""Teacher's material -> faithful English reel script (and revisions after teacher corrections)."""

import json

from .config import Settings
from .models import Flag, Script, ScriptLine, SourceText, TopicInfo
from .prompts import WRITER_SYSTEM

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "parts": {"type": "integer", "minimum": 1, "maximum": 2},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "part": {"type": "integer", "minimum": 1, "maximum": 2},
                    "role": {"type": "string", "enum": ["header", "teach", "recap", "summary"]},
                    "en": {"type": "string", "description": "The English line, one sentence, spoken in the reel."},
                    "source": {"type": "string", "description": "The teacher's exact words this line comes from, in their original language."},
                },
                "required": ["part", "role", "en", "source"],
            },
        },
        "flags": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["possible_error", "untaught_term", "unclear", "too_long", "other"]},
                    "note": {"type": "string"},
                },
                "required": ["kind", "note"],
            },
        },
    },
    "required": ["parts", "lines", "flags"],
}


def material_block(sources: list[SourceText]) -> str:
    chunks = []
    for i, s in enumerate(sources, 1):
        lang = f", {s.language}" if s.language else ""
        chunks.append(f'<material n="{i}" type="{s.kind}" file="{s.label}"{lang}>\n{s.text}\n</material>')
    return "\n\n".join(chunks)


def topic_block(topic: TopicInfo) -> str:
    style = "IMPORTANT topic (gold card)" if topic.important else "normal topic"
    return f"Subject: {topic.subject}\nChapter: {topic.chapter}\nSubtopic: {topic.subtopic}\nStyle: {style}"


def estimate_seconds(lines: list[ScriptLine], parts: int, wps: float) -> list[float]:
    out = []
    for p in range(1, parts + 1):
        words = sum(len(l.en.split()) for l in lines if l.part == p)
        out.append(round(words / wps, 1))
    return out


def _build(raw: dict, topic: TopicInfo, language: str, settings: Settings) -> Script:
    lines = [
        ScriptLine(n=i, part=l.get("part", 1), role=l["role"], en=l["en"].strip(), source=l["source"].strip())
        for i, l in enumerate(raw["lines"], 1)
    ]
    parts = max([l.part for l in lines] + [1])
    flags = [Flag(**f) for f in raw.get("flags", [])]
    secs = estimate_seconds(lines, parts, settings.words_per_second)
    for p, s in enumerate(secs, 1):
        if s > settings.target_max_seconds + 5:
            flags.append(Flag(kind="too_long", note=f"Part {p} is about {s:.0f} s, longer than the {settings.target_max_seconds} s target."))
    return Script(topic=topic, teacher_language=language, lines=lines, parts=parts, est_seconds=secs, flags=flags)


def write_script(sources: list[SourceText], topic: TopicInfo, language: str, llm, settings: Settings) -> Script:
    prompt = (
        f"{topic_block(topic)}\n\nThe teacher's material (their language: {language}):\n\n"
        f"{material_block(sources)}\n\nWrite the reel script by calling write_script."
    )
    raw = llm.ask(
        system=WRITER_SYSTEM,
        content=prompt,
        tool_name="write_script",
        tool_description="Return the faithful English reel script.",
        schema=SCRIPT_SCHEMA,
        max_tokens=6000,
    )
    return _build(raw, topic, language, settings)


def revise_script(
    script: Script, sources: list[SourceText], correction: str, llm, settings: Settings, from_reviewer: bool = False
) -> Script:
    """Apply a correction.

    A teacher's correction counts as new teacher material. A reviewer's note (from the
    faithfulness check) does not: it can only make the script closer to the teacher's material.
    """
    current = [{"part": l.part, "role": l.role, "en": l.en, "source": l.source} for l in script.lines]
    if from_reviewer:
        ask = (
            f"<reviewer_notes>\n{correction}\n</reviewer_notes>\n\n"
            "A reviewer found these faithfulness problems. Fix them using only the teacher's material: "
            "remove or reword anything the teacher did not say, and restore anything missing. "
            "Keep every other line as it is. Return the full script by calling write_script."
        )
    else:
        ask = (
            f"<teacher_correction>\n{correction}\n</teacher_correction>\n\n"
            "Apply the teacher's correction. Change only what the correction is about and keep every other line as it is. "
            "Lines that come from the correction use the correction's words as their source. Return the full script by calling write_script."
        )
    prompt = (
        f"{topic_block(script.topic)}\n\nThe teacher's material (their language: {script.teacher_language}):\n\n"
        f"{material_block(sources)}\n\nCurrent script:\n{json.dumps(current, ensure_ascii=False, indent=1)}\n\n{ask}"
    )
    raw = llm.ask(
        system=WRITER_SYSTEM,
        content=prompt,
        tool_name="write_script",
        tool_description="Return the full revised reel script.",
        schema=SCRIPT_SCHEMA,
        max_tokens=6000,
    )
    return _build(raw, script.topic, script.teacher_language, settings)
