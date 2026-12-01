"""Command line: python -m teacher_reel --help"""

import argparse
import json
import sys
from pathlib import Path

from .config import load_settings
from .llm import ClaudeLLM
from .models import Script, FaithCheck, SourceText, TopicInfo
from .pipeline import Result, apply_correction, gather_sources, make_script, save
from .transcribe import transcribe


def _common_topic(p: argparse.ArgumentParser) -> None:
    p.add_argument("--subject", required=True, choices=["Maths", "Physics", "Chemistry"])
    p.add_argument("--chapter", required=True)
    p.add_argument("--subtopic", required=True)
    p.add_argument("--important", action="store_true", help="Important topic: gold card style.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="teacher_reel", description="Turn a teacher's explanation into a faithful English reel script.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("script", help="Make a script from the teacher's material.")
    s.add_argument("--audio", help="Teacher's voice recording (any language).")
    s.add_argument("--notes", action="append", default=[], help="Notes as PDF or image. Can repeat.")
    s.add_argument("--photo", action="append", default=[], help="Whiteboard photo. Can repeat.")
    s.add_argument("--text", help="Typed explanation, or @file.txt to read it from a file.")
    _common_topic(s)
    s.add_argument("--out", default="out")

    c = sub.add_parser("correct", help="Apply a teacher's correction to a saved script.")
    c.add_argument("folder", help="Output folder from the script command.")
    c.add_argument("--say", help="Recording of the teacher saying what to change.")
    c.add_argument("--text", help="Typed correction.")

    a = ap.parse_args(argv)
    settings = load_settings()
    llm = ClaudeLLM(settings.anthropic_api_key, settings.claude_model)

    if a.cmd == "script":
        text = a.text
        if text and text.startswith("@"):
            text = Path(text[1:]).read_text(encoding="utf-8")
        sources = gather_sources(
            llm,
            audio=a.audio,
            notes=tuple(a.notes),
            photos=tuple(a.photo),
            text=text,
            transcriber=lambda path: transcribe(path, settings.elevenlabs_api_key, settings.stt_model),
        )
        topic = TopicInfo(subject=a.subject, chapter=a.chapter, subtopic=a.subtopic, important=a.important)
        result = make_script(sources, topic, llm, settings)
        folder = save(result, a.out)
    else:
        folder = Path(a.folder)
        saved = json.loads((folder / "script.json").read_text(encoding="utf-8"))
        sources = [SourceText(**x) for x in json.loads((folder / "sources.json").read_text(encoding="utf-8"))]
        prev = Result(sources=sources, script=Script(**saved["script"]), check=FaithCheck(**saved["check"]))
        if a.say:
            correction = transcribe(a.say, settings.elevenlabs_api_key, settings.stt_model).text
        elif a.text:
            correction = a.text
        else:
            print("Give the correction with --say or --text.", file=sys.stderr)
            return 2
        result = apply_correction(prev, correction, llm, settings)
        folder = save(result, folder.parent)

    for line in result.log:
        print(line)
    print(f"\nSaved to {folder}/ (open review.md to check the script)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
