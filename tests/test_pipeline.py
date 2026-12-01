"""Tests with a fake Claude, so they run without API keys or network."""

import json

from teacher_reel.config import Settings
from teacher_reel.models import SourceText, TopicInfo
from teacher_reel.pipeline import apply_correction, make_script, review_markdown, save

SETTINGS = Settings(anthropic_api_key="x", elevenlabs_api_key="x", claude_model="fake", stt_model="fake")
TOPIC = TopicInfo(subject="Physics", chapter="Kinematics", subtopic="Projectile motion: max height", important=True)
VOICE = SourceText(kind="voice", label="rec.m4a", language="Hindi", text="aage wali speed kabhi change nahi hoti. top pe upar wali speed zero.")

GOOD_SCRIPT = {
    "parts": 1,
    "lines": [
        {"part": 1, "role": "header", "en": "Projectile motion: maximum height.", "source": "projectile motion mein maximum height"},
        {"part": 1, "role": "teach", "en": "The sideways speed never changes.", "source": "aage wali speed kabhi change nahi hoti"},
        {"part": 1, "role": "teach", "en": "At the top, the upward speed is zero.", "source": "top pe upar wali speed zero"},
    ],
    "flags": [],
}
BAD_SCRIPT = json.loads(json.dumps(GOOD_SCRIPT))
BAD_SCRIPT["lines"].append({"part": 1, "role": "teach", "en": "Air resistance is ignored.", "source": "?"})


class FakeLLM:
    """Replies by tool name. `scripts` and `checks` are consumed in order."""

    def __init__(self, scripts, checks):
        self.scripts = list(scripts)
        self.checks = list(checks)
        self.calls = []

    def ask(self, system, content, tool_name, tool_description, schema, max_tokens=4000):
        self.calls.append((tool_name, content))
        if tool_name == "write_script":
            return self.scripts.pop(0)
        if tool_name == "report_check":
            return self.checks.pop(0)
        if tool_name == "translations":
            payload = json.loads(content.split("\n\n", 1)[1])
            return {"lines": [{"n": x["n"], "text": "HI: " + x["text"]} for x in payload]}
        if tool_name == "report_language":
            return {"language": "Hindi"}
        raise AssertionError(tool_name)


def test_clean_script_passes_and_is_back_translated(tmp_path):
    llm = FakeLLM([GOOD_SCRIPT], [{"issues": [], "passed": True}])
    r = make_script([VOICE], TOPIC, llm, SETTINGS)
    assert r.check.passed
    assert r.script.teacher_language == "Hindi"
    assert all(l.back and l.back.startswith("HI: ") for l in r.script.lines)
    assert [c[0] for c in llm.calls] == ["write_script", "report_check", "translations"]
    folder = save(r, tmp_path)
    md = (folder / "review.md").read_text(encoding="utf-8")
    assert "Gold card" in md and "From the teacher" in md


def test_added_content_triggers_a_fix():
    issue = {"issues": [{"line": 4, "problem": "added", "detail": "Teacher never mentioned air resistance."}], "passed": False}
    llm = FakeLLM([BAD_SCRIPT, GOOD_SCRIPT], [issue, {"issues": [], "passed": True}])
    r = make_script([VOICE], TOPIC, llm, SETTINGS)
    assert r.check.passed
    assert len(r.script.lines) == 3
    revise_prompt = llm.calls[2][1]
    assert "reviewer_notes" in revise_prompt and "air resistance" in revise_prompt


def test_passed_is_ignored_when_issues_listed():
    contradictory = {"issues": [{"line": 2, "problem": "changed_meaning", "detail": "x"}], "passed": True}
    llm = FakeLLM([GOOD_SCRIPT, GOOD_SCRIPT], [contradictory, contradictory])
    r = make_script([VOICE], TOPIC, llm, SETTINGS)
    assert not r.check.passed
    assert "Needs the teacher's attention" in review_markdown(r)


def test_english_teacher_gets_no_back_translation():
    english = VOICE.model_copy(update={"language": "English"})
    llm = FakeLLM([GOOD_SCRIPT], [{"issues": [], "passed": True}])
    r = make_script([english], TOPIC, llm, SETTINGS)
    assert all(l.back is None for l in r.script.lines)
    assert "translations" not in [c[0] for c in llm.calls]


def test_long_script_is_flagged():
    long = json.loads(json.dumps(GOOD_SCRIPT))
    long["lines"][1]["en"] = " ".join(["word"] * 150)
    llm = FakeLLM([long], [{"issues": [], "passed": True}])
    r = make_script([VOICE], TOPIC, llm, SETTINGS)
    assert any(f.kind == "too_long" for f in r.script.flags)


def test_teacher_correction_becomes_a_source():
    llm = FakeLLM([GOOD_SCRIPT, GOOD_SCRIPT], [{"issues": [], "passed": True}, {"issues": [], "passed": True}])
    r = make_script([VOICE], TOPIC, llm, SETTINGS)
    r2 = apply_correction(r, "line 3 mein 'zero' ke saath 'bilkul' bolo", llm, SETTINGS)
    assert r2.sources[-1].label == "teacher correction"
    assert "teacher_correction" in llm.calls[3][1]


def test_json_fallback_from_text():
    from teacher_reel.llm import _json_from_text

    assert _json_from_text('Here:\n```json\n{"language": "Hindi"}\n```') == {"language": "Hindi"}
    assert _json_from_text('{"a": 1}') == {"a": 1}
    assert _json_from_text("no json here") is None
