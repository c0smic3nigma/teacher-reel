"""Tests for the video step that don't need Manim, FFmpeg or any API."""

from teacher_reel.models import Script, ScriptLine, TopicInfo
from teacher_reel.reel import build_scene, check_code, method_source
from teacher_reel.voice import LineTiming, Voiceover, line_timings
from pathlib import Path


def _lines():
    return [ScriptLine(n=1, role="header", en="Hello there.", source="x"), ScriptLine(n=2, role="teach", en="Speed is zero.", source="x")]


def test_line_timings_follow_the_characters():
    text = "Hello there. Speed is zero."
    starts = [i * 0.1 for i in range(len(text))]
    t = line_timings(_lines(), {"character_start_times_seconds": starts, "character_end_times_seconds": [s + 0.1 for s in starts]})
    assert t[0].start == 0 and abs(t[1].start - 1.3) < 1e-9
    assert t[0].end == t[1].start  # first line holds until the second starts
    assert abs(t[1].end - 2.7) < 1e-9


def test_check_code_blocks_unsafe_and_latex():
    assert check_code(1, "self.show(txt('hi'))") == []
    assert any("MathTex" in p for p in check_code(1, "self.show(MathTex('x'))"))
    assert any("imports" in p for p in check_code(1, "import os"))
    assert any("open" in p for p in check_code(1, "open('x')"))
    assert any("__class__" in p for p in check_code(1, "x = self.__class__"))
    assert any("include_numbers" in p for p in check_code(1, "Axes(axis_config={'x': 1}, include_numbers=True)"))
    assert any("syntax" in p for p in check_code(1, "self.play(("))


def test_built_scene_is_valid_python():
    script = Script(topic=TopicInfo(subject="Physics", chapter="K", subtopic="S", important=False), teacher_language="Hindi",
                    lines=_lines(), parts=1, est_seconds=[3])
    voice = Voiceover(audio_path=Path("voice.mp3"), duration=3.0, timings=[LineTiming(1, 0, 1.3), LineTiming(2, 1.3, 3.0)])
    visuals = {"color_meanings": [], "lines": [
        {"n": 1, "keywords": [{"word": "Hello", "color": "MINT"}], "keep_previous": True, "code": "pass"},
        {"n": 2, "keywords": [{"word": "not in line", "color": "RED_"}], "keep_previous": False, "code": "self.show(txt('v = 0'), run_time=0.5)"},
    ]}
    src = build_scene(script, script.lines, voice, visuals, skip={1})
    compile(src, "reel_scene.py", "exec")
    assert "def line_2" in src and "def line_1" not in src
    import base64, json, re
    data = json.loads(base64.b64decode(re.search(r'b64decode\("([^"]+)"\)', src).group(1)))
    assert [l["keep_previous"] for l in data["lines"]] == [False, False]
    assert method_source(3, "x = 1\nself.wait(0.1)").startswith("    def line_3(self, dur):\n        x = 1")
