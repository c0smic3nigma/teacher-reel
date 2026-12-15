"""Approved script -> finished reel video (MP4, 1080x1920, voice + animation + captions)."""

import ast
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .models import Script, ScriptLine
from .prompts import VISUALS_SYSTEM
from .reel_template import TEMPLATE
from .voice import Voiceover, make_voiceover

COLOR_NAMES = ["WHITE_", "GREY_", "MINT", "GOLD", "RED_", "BLUE_", "ORANGE_", "PURPLE_", "GREEN_", "PINK_"]

VISUALS_SCHEMA = {
    "type": "object",
    "properties": {
        "color_meanings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"thing": {"type": "string"}, "color": {"type": "string", "enum": COLOR_NAMES}},
                "required": ["thing", "color"],
            },
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "keywords": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"word": {"type": "string"}, "color": {"type": "string", "enum": COLOR_NAMES}},
                            "required": ["word", "color"],
                        },
                    },
                    "keep_previous": {
                        "type": "boolean",
                        "description": "true only if this line adds to the previous line's drawing (e.g. the next step on the same diagram). false = the screen is cleared first.",
                    },
                    "code": {"type": "string", "description": "Body of `def line_<n>(self, dur):` (no def line, 4-space indents inside)."},
                },
                "required": ["n", "keywords", "keep_previous", "code"],
            },
        },
    },
    "required": ["color_meanings", "lines"],
}

BANNED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "input", "print", "os", "sys", "subprocess", "shutil", "pathlib", "Path", "builtins", "importlib", "socket",
    "requests", "urllib", "config", "DATA",
    # LaTeX-based (users may not have LaTeX installed)
    "MathTex", "Tex", "SingleStringMathTex", "DecimalNumber", "Integer", "Variable", "BraceLabel", "Title",
    "BulletedList", "MathTable", "IntegerTable", "DecimalTable", "Matrix", "IntegerMatrix", "DecimalMatrix",
}
BANNED_ATTRS = {"get_axis_labels", "get_x_axis_label", "get_y_axis_label", "add_coordinates", "get_graph_label"}


@dataclass
class ReelResult:
    video: Path
    scene_file: Path
    voice: Voiceover
    problems: list[str]


def check_code(n: int, body: str) -> list[str]:
    """Return problems with one line's code: syntax, unsafe calls, LaTeX use."""
    src = f"def line_{n}(self, dur):\n" + textwrap.indent(textwrap.dedent(body).strip() or "pass", "    ")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"syntax error: {e.msg} (line {e.lineno})"]
    probs = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            probs.append("imports are not allowed")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            probs.append(f"'{node.id}' is not allowed")
        elif isinstance(node, ast.Attribute) and (node.attr in BANNED_ATTRS or node.attr.startswith("__")):
            probs.append(f"'.{node.attr}' is not allowed")
        elif isinstance(node, ast.keyword) and node.arg == "include_numbers" and not (
            isinstance(node.value, ast.Constant) and node.value.value is False
        ):
            probs.append("include_numbers needs LaTeX; leave it off")
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Lambda)) and getattr(node, "name", "") != f"line_{n}":
            if not isinstance(node, ast.Lambda):
                probs.append("define everything inside the method")
    return sorted(set(probs))


def method_source(n: int, body: str) -> str:
    body = textwrap.dedent(body).strip() or "pass"
    return f"    def line_{n}(self, dur):\n" + textwrap.indent(body, "        ") + "\n"


def lines_prompt(script: Script, lines: list[ScriptLine], voice: Voiceover) -> str:
    t = script.topic
    timing = {x.n: x for x in voice.timings}
    rows = [
        {"n": l.n, "role": l.role, "text": l.en, "seconds": round(timing[l.n].end - timing[l.n].start, 2)}
        for l in lines
    ]
    style = "IMPORTANT topic: gold card, ACCENT = GOLD" if t.important else "normal topic, ACCENT = MINT"
    return (
        f"Subject: {t.subject}\nChapter: {t.chapter}\nSubtopic: {t.subtopic}\nStyle: {style}\n\n"
        f"Script lines with how long each is spoken:\n{json.dumps(rows, ensure_ascii=False, indent=1)}\n\n"
        "Write the drawing for every line by calling write_visuals."
    )


def design_visuals(script: Script, lines: list[ScriptLine], voice: Voiceover, llm) -> dict:
    return llm.ask(
        system=VISUALS_SYSTEM,
        content=lines_prompt(script, lines, voice),
        tool_name="write_visuals",
        tool_description="Return the colour meanings and the Manim code for each line.",
        schema=VISUALS_SCHEMA,
        max_tokens=16000,
    )


def fix_visuals(script: Script, lines: list[ScriptLine], voice: Voiceover, visuals: dict, problems: dict[int, list[str]], llm) -> dict:
    bad = [l for l in visuals["lines"] if l["n"] in problems]
    notes = "\n".join(f"line {n}: " + "; ".join(p) for n, p in problems.items())
    prompt = (
        lines_prompt(script, lines, voice)
        + f"\n\nColour meanings already used (keep them): {json.dumps(visuals['color_meanings'], ensure_ascii=False)}\n\n"
        + f"These lines have problems:\n{notes}\n\nTheir current code:\n{json.dumps(bad, ensure_ascii=False, indent=1)}\n\n"
        + "Return write_visuals with ONLY the fixed lines (same n), following every rule."
    )
    fixed = llm.ask(
        system=VISUALS_SYSTEM, content=prompt, tool_name="write_visuals",
        tool_description="Return the fixed lines.", schema=VISUALS_SCHEMA, max_tokens=12000,
    )
    by_n = {l["n"]: l for l in visuals["lines"]}
    for l in fixed.get("lines", []):
        if l["n"] in by_n:
            by_n[l["n"]] = l
    return {"color_meanings": visuals["color_meanings"], "lines": [by_n[k] for k in sorted(by_n)]}


def static_problems(visuals: dict) -> dict[int, list[str]]:
    out = {}
    for l in visuals["lines"]:
        p = check_code(l["n"], l.get("code", ""))
        if p:
            out[l["n"]] = p
    return out


def build_scene(script: Script, lines: list[ScriptLine], voice: Voiceover, visuals: dict, skip: set[int] = frozenset()) -> str:
    vis = {l["n"]: l for l in visuals["lines"]}
    timing = {x.n: x for x in voice.timings}
    data = {
        "important": script.topic.important,
        "chapter": script.topic.chapter,
        "subtopic": script.topic.subtopic,
        "audio": str(voice.audio_path.resolve()),
        "duration": voice.duration,
        "lines": [
            {
                "n": l.n, "en": l.en, "start": timing[l.n].start, "end": timing[l.n].end,
                "keywords": [k for k in vis.get(l.n, {}).get("keywords", []) if k["word"] in l.en],
                "keep_previous": bool(vis.get(l.n, {}).get("keep_previous", False)) and i > 0,
            }
            for i, l in enumerate(lines)
        ],
    }
    methods = "".join(
        method_source(l.n, vis[l.n]["code"]) for l in lines if l.n in vis and l.n not in skip
    ) or "    pass\n"
    encoded = base64.b64encode(json.dumps(data, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return TEMPLATE.replace("{data}", encoded).replace("{line_methods}", methods)


def render(scene_file: Path, out_dir: Path, name: str, timeout: int = 1800) -> tuple[Path | None, str]:
    cmd = [
        sys.executable, "-m", "manim", "render", str(scene_file), "Reel",
        "-r", "1080,1920", "--fps", "30", "--media_dir", str(out_dir / "media"), "-o", name, "--disable_caching",
    ]
    # UTF-8 so symbols like θ and ² don't break on Windows.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace", env=env)
    log = (proc.stdout or "") + "\n" + (proc.stderr or "")
    found = sorted((out_dir / "media").rglob(f"{name}.mp4"), key=lambda p: p.stat().st_mtime)
    return (found[-1] if proc.returncode == 0 and found else None), log


def runtime_problems(log: str) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for m in re.finditer(r"LINE_ERROR (\d+): (.+)", log):
        out.setdefault(int(m.group(1)), []).append("crashed while rendering: " + m.group(2).strip()[:300])
    for m in re.finditer(r"LINE_LAYOUT (\d+): (.+)", log):
        out.setdefault(int(m.group(1)), []).append("goes outside the drawing area (" + m.group(2).strip() + ")")
    for m in re.finditer(r"LINE_OVERRUN (\d+): ([\d.]+)s", log):
        out.setdefault(int(m.group(1)), []).append(f"animations ran {m.group(2)} s too long; make them shorter")
    return out


def make_part(script: Script, part: int, out_dir: Path, llm, settings: Settings, tts=None, log=print) -> ReelResult:
    lines = [l for l in script.lines if l.part == part]
    out_dir.mkdir(parents=True, exist_ok=True)

    log(f"Part {part}: making the voiceover…")
    kwargs = {"tts": tts} if tts else {}
    voice = make_voiceover(lines, out_dir, settings.elevenlabs_api_key, settings.tts_model, max_seconds=settings.target_max_seconds, **kwargs)
    log(f"Voice: {voice.duration:.1f} s" + (f" (sped up {voice.speed:.2f}×)" if voice.speed > 1 else ""))

    log("Designing the animation…")
    visuals = design_visuals(script, lines, voice, llm)
    probs = static_problems(visuals)
    if probs:
        log(f"Fixing {len(probs)} line(s) before rendering…")
        visuals = fix_visuals(script, lines, voice, visuals, probs, llm)
    skip = set(static_problems(visuals))  # still unsafe/invalid -> leave that line as captions only

    scene_file = out_dir / "reel_scene.py"
    name = f"reel_part{part}"
    problems: list[str] = []
    for attempt in range(2):
        scene_file.write_text(build_scene(script, lines, voice, visuals, skip), encoding="utf-8")
        (out_dir / "visuals.json").write_text(json.dumps(visuals, ensure_ascii=False, indent=2), encoding="utf-8")
        log("Rendering the video (this takes a few minutes)…")
        video, render_log = render(scene_file, out_dir, name)
        (out_dir / "render.log").write_text(render_log, encoding="utf-8")
        if video is None:
            if attempt == 0:
                log("Render failed; retrying without the drawings that may have caused it…")
                skip = {l.n for l in lines}
                continue
            tail = "\n".join(render_log.strip().splitlines()[-15:])
            raise RuntimeError(f"Manim could not render the reel. Last lines of the log:\n{tail}")
        rprobs = runtime_problems(render_log)
        if not rprobs or attempt == 1:
            problems = [f"line {n}: " + "; ".join(p) for n, p in rprobs.items()]
            if skip:
                problems.append("captions only (no drawing) for line(s) " + ", ".join(map(str, sorted(skip))))
            return ReelResult(video=video, scene_file=scene_file, voice=voice, problems=problems)
        log(f"{len(rprobs)} line(s) had drawing problems; asking Claude to fix them and rendering again…")
        visuals = fix_visuals(script, lines, voice, visuals, rprobs, llm)
        skip |= set(static_problems(visuals))
    raise RuntimeError("Rendering did not finish.")


def check_tools() -> None:
    if importlib.util.find_spec("manim") is None:
        raise RuntimeError(
            f"Manim is not installed for this Python ({sys.executable}). In PowerShell run: python -m pip install manim"
        )
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"'{tool}' was not found. Install FFmpeg and make sure '{tool} -version' works in PowerShell.")


def make_reel(script: Script, out_dir: Path, llm, settings: Settings, tts=None, log=print) -> list[ReelResult]:
    check_tools()
    return [make_part(script, p, out_dir / f"part{p}", llm, settings, tts=tts, log=log) for p in range(1, script.parts + 1)]
