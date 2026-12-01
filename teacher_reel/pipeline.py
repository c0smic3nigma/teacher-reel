"""The whole first step: teacher's material in, checked English script + back-translation out."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .checker import check_script
from .config import Settings
from .extract import extract
from .models import FaithCheck, Script, SourceText, TopicInfo
from .script_writer import revise_script, write_script
from .translate import back_translate

LANG_SCHEMA = {
    "type": "object",
    "properties": {"language": {"type": "string", "description": "Language name in English, e.g. Hindi, Marathi, English. If mixed, the main one."}},
    "required": ["language"],
}


@dataclass
class Result:
    sources: list[SourceText]
    script: Script
    check: FaithCheck
    log: list[str] = field(default_factory=list)


def detect_language(text: str, llm) -> str:
    out = llm.ask(
        system="Identify the main language a teacher used. Hinglish counts as Hindi.",
        content=text[:3000],
        tool_name="report_language",
        tool_description="Report the main language.",
        schema=LANG_SCHEMA,
        max_tokens=200,
    )
    return out["language"].strip() or "Unknown"


def gather_sources(
    llm,
    audio: Optional[str] = None,
    notes: tuple[str, ...] = (),
    photos: tuple[str, ...] = (),
    text: Optional[str] = None,
    transcriber: Optional[Callable[[str], SourceText]] = None,
) -> list[SourceText]:
    sources: list[SourceText] = []
    if audio:
        if transcriber is None:
            raise ValueError("A transcriber is needed for audio input.")
        sources.append(transcriber(audio))
    for n in notes:
        sources.append(extract(n, "notes", llm))
    for p in photos:
        sources.append(extract(p, "whiteboard", llm))
    if text:
        sources.append(SourceText(kind="notes", label="typed text", text=text.strip()))
    if not sources:
        raise ValueError("Give at least one input: a voice recording, notes, a whiteboard photo or typed text.")
    return sources


def teacher_language(sources: list[SourceText], llm) -> str:
    # The voice recording is the best signal; then any written material.
    for s in sources:
        if s.kind == "voice" and s.language and s.language != "Unknown":
            return s.language
    for s in sources:
        if s.language and s.language != "Unknown":
            return s.language
    return detect_language("\n".join(s.text for s in sources), llm)


def issues_text(check: FaithCheck) -> str:
    return "\n".join(f"- line {i.line if i.line else '(whole script)'}: {i.problem}: {i.detail}" for i in check.issues)


def make_script(sources: list[SourceText], topic: TopicInfo, llm, settings: Settings, max_fixes: int = 1) -> Result:
    log: list[str] = []
    language = teacher_language(sources, llm)
    log.append(f"Teacher's language: {language}")

    script = write_script(sources, topic, language, llm, settings)
    log.append(f"Script written: {len(script.lines)} lines, {script.parts} part(s), ~{script.est_seconds} s")

    check = check_script(script, sources, llm)
    fixes = 0
    while not check.passed and fixes < max_fixes:
        fixes += 1
        log.append(f"Check found {len(check.issues)} issue(s); fixing (attempt {fixes}).")
        script = revise_script(script, sources, issues_text(check), llm, settings, from_reviewer=True)
        check = check_script(script, sources, llm)
    log.append("Faithfulness check passed." if check.passed else f"Faithfulness check still has {len(check.issues)} issue(s); shown to the teacher.")

    script = back_translate(script, llm)
    return Result(sources=sources, script=script, check=check, log=log)


def apply_correction(result: Result, correction: str, llm, settings: Settings) -> Result:
    """Teacher said what to change on the check screen."""
    sources = result.sources + [SourceText(kind="voice", label="teacher correction", text=correction, language=result.script.teacher_language)]
    script = revise_script(result.script, sources, correction, llm, settings)
    check = check_script(script, sources, llm)
    script = back_translate(script, llm)
    return Result(sources=sources, script=script, check=check, log=result.log + ["Teacher correction applied."])


# ---------- saving ----------

def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "reel"


def review_markdown(r: Result) -> str:
    s = r.script
    t = s.topic
    card = "★ Gold card (important)" if t.important else "Normal card"
    out = [
        f"# {t.subtopic}",
        f"{t.subject} · {t.chapter} · {card}",
        f"Teacher's language: {s.teacher_language} · Parts: {s.parts} · Estimated length: "
        + ", ".join(f"part {i} ≈ {sec:.0f} s" for i, sec in enumerate(s.est_seconds, 1)),
        "",
        "## Faithfulness check",
        "Passed: nothing added, changed, dropped or reordered." if r.check.passed else "Needs the teacher's attention:",
    ]
    for i in r.check.issues:
        out.append(f"- Line {i.line or '-'} · {i.problem.replace('_', ' ')}: {i.detail}")
    if s.flags:
        out += ["", "## Notes for the teacher (not changed in the script)"]
        out += [f"- {f.kind.replace('_', ' ')}: {f.note}" for f in s.flags]
    out += ["", "## Script"]
    part = 0
    for l in s.lines:
        if s.parts > 1 and l.part != part:
            part = l.part
            out += ["", f"### Part {part}"]
        out.append(f"{l.n}. **{l.en}**  ")
        if l.back:
            out.append(f"   {s.teacher_language}: {l.back}  ")
        out.append(f"   _From the teacher: “{l.source}”_")
    return "\n".join(out) + "\n"


def save(r: Result, out_dir: str | Path = "out") -> Path:
    folder = Path(out_dir) / slugify(r.script.topic.subtopic)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sources.json").write_text(json.dumps([s.model_dump() for s in r.sources], ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "script.json").write_text(
        json.dumps({"script": r.script.model_dump(), "check": r.check.model_dump()}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (folder / "review.md").write_text(review_markdown(r), encoding="utf-8")
    return folder
