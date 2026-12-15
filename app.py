"""Teacher-to-Reel website (Gradio). Run it with `python app.py`, then open http://127.0.0.1:7860."""

import html
import json
import os
import shutil
import sys
from pathlib import Path

import gradio as gr

from teacher_reel.config import load_settings
from teacher_reel.llm import ClaudeLLM
from teacher_reel.models import FaithCheck, Script, SourceText, TopicInfo
from teacher_reel.pipeline import Result, apply_correction, gather_sources, make_script, slugify
from teacher_reel.transcribe import transcribe

SETTINGS = load_settings()
GOLD_CHOICE = "★ Yes, important (gold card)"
NORMAL_CHOICE = "Normal topic (normal card)"


def _llm():
    if not SETTINGS.anthropic_api_key:
        raise gr.Error("The Claude key is missing. Put it after ANTHROPIC_API_KEY= in the .env file in the project folder, save, then restart the app.")
    return ClaudeLLM(SETTINGS.anthropic_api_key, SETTINGS.claude_model)


def _transcriber(path: str) -> SourceText:
    if not SETTINGS.elevenlabs_api_key:
        raise gr.Error("The ElevenLabs key is missing. Put it after ELEVENLABS_API_KEY= in the .env file in the project folder, save, then restart the app.")
    return transcribe(path, SETTINGS.elevenlabs_api_key, SETTINGS.stt_model)


def _paths(files) -> tuple[str, ...]:
    if not files:
        return ()
    return tuple(f if isinstance(f, str) else f.name for f in files)


def _to_state(r: Result) -> dict:
    return {
        "sources": [s.model_dump() for s in r.sources],
        "script": r.script.model_dump(),
        "check": r.check.model_dump(),
        "log": r.log,
    }


def _from_state(d: dict) -> Result:
    return Result(
        sources=[SourceText(**s) for s in d["sources"]],
        script=Script(**d["script"]),
        check=FaithCheck(**d["check"]),
        log=d.get("log", []),
    )


# ---------- review view ----------

def review_html(r: Result) -> str:
    e = html.escape
    s, t = r.script, r.script.topic
    gold = t.important
    accent = "#F2C14E" if gold else "#FF7A1A"
    chip = "★ Gold card" if gold else "Normal card"
    secs = " · ".join(f"part {i} ≈ {x:.0f} s" for i, x in enumerate(s.est_seconds, 1)) if s.parts > 1 else f"≈ {s.est_seconds[0]:.0f} s"

    out = [f'<div class="tr-review" style="--accent:{accent}">']
    out.append(
        f'<div class="tr-head"><div class="tr-kicker">{e(t.subject)} · {e(t.chapter)}</div>'
        f'<div class="tr-title">{e(t.subtopic)}</div>'
        f'<div class="tr-chips"><span>Teacher spoke: {e(s.teacher_language)}</span><span>Reel {secs}</span>'
        f'<span class="tr-accent">{chip}</span></div></div>'
    )
    if r.check.passed:
        out.append('<div class="tr-ok">✓ Every point comes from your explanation. Nothing was added, changed, left out or moved.</div>')
    else:
        items = "".join(
            f"<li>Line {i.line or '–'}: <b>{e(i.problem.replace('_', ' '))}</b>. {e(i.detail)}</li>" for i in r.check.issues
        )
        out.append(f'<div class="tr-warn"><b>Please check these lines.</b><ul>{items}</ul></div>')
    if s.flags:
        items = "".join(f"<li><b>{e(f.kind.replace('_', ' '))}</b>: {e(f.note)}</li>" for f in s.flags)
        out.append(f'<div class="tr-note"><b>Notes for you (the script was not changed)</b><ul>{items}</ul></div>')

    part = 0
    for l in s.lines:
        if s.parts > 1 and l.part != part:
            part = l.part
            out.append(f'<div class="tr-part">Reel {part}</div>')
        back = f'<div class="tr-back" lang="hi">{e(l.back)}</div>' if l.back else ""
        out.append(
            f'<div class="tr-line"><div class="tr-n">{l.n}</div><div class="tr-body">'
            f'<div class="tr-en">{e(l.en)}</div>{back}'
            f'<div class="tr-src">Your words: “{e(l.source)}”</div></div></div>'
        )
    out.append("</div>")
    return "".join(out)


# ---------- actions ----------

def make(audio, notes, photos, typed, subject, chapter, subtopic, importance, progress=gr.Progress()):
    if not (audio or notes or photos or (typed or "").strip()):
        raise gr.Error("Add your explanation first: speak, upload notes, or add a whiteboard photo.")
    if not (chapter or "").strip() or not (subtopic or "").strip():
        raise gr.Error("Please fill in the chapter and topic.")
    llm = _llm()
    progress(0.1, desc="Listening and reading your material…")
    try:
        sources = gather_sources(
            llm, audio=audio, notes=_paths(notes), photos=_paths(photos), text=(typed or "").strip() or None, transcriber=_transcriber
        )
        topic = TopicInfo(subject=subject, chapter=chapter.strip(), subtopic=subtopic.strip(), important=(importance == GOLD_CHOICE))
        progress(0.4, desc="Writing the script and checking it…")
        result = make_script(sources, topic, llm, SETTINGS)
    except gr.Error:
        raise
    except Exception as exc:  # show a readable message to the teacher
        raise gr.Error(f"Something went wrong: {exc}")
    return review_html(result), _to_state(result), gr.update(visible=True)


def correct(state, say, typed, progress=gr.Progress()):
    if not state:
        raise gr.Error("Make the script first.")
    llm = _llm()
    text = (typed or "").strip()
    if say:
        progress(0.1, desc="Listening to your correction…")
        text = (_transcriber(say).text + "\n" + text).strip()
    if not text:
        raise gr.Error("Say or type what to change.")
    progress(0.4, desc="Updating the script…")
    try:
        result = apply_correction(_from_state(state), text, llm, SETTINGS)
    except Exception as exc:
        raise gr.Error(f"Something went wrong: {exc}")
    return review_html(result), _to_state(result), None, ""


def make_video(state, progress=gr.Progress()):
    """Approved script -> reel video(s), saved in the project's out/ folder."""
    if not state:
        raise gr.Error("Make the script first.")
    from teacher_reel.reel import make_reel

    r = _from_state(state)
    llm = _llm()
    if not SETTINGS.elevenlabs_api_key:
        raise gr.Error("The ElevenLabs key is missing from the .env file.")
    out_dir = Path("out") / slugify(r.script.topic.subtopic)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "approved_script.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    steps = []

    def log(msg):
        steps.append(msg)
        progress(min(0.9, 0.1 + 0.15 * len(steps)), desc=msg)
        print(msg, flush=True)

    try:
        results = make_reel(r.script, out_dir, llm, SETTINGS, log=log)
    except Exception as exc:
        raise gr.Error(f"Could not make the reel: {exc}")

    files = []
    for i, res in enumerate(results, 1):
        final = out_dir / (f"reel_part{i}.mp4" if len(results) > 1 else "reel.mp4")
        shutil.copyfile(res.video, final)
        files.append(str(final.resolve()))
    notes = [p for res in results for p in res.problems]
    msg = f"### ✓ Your reel is ready\nSaved in `{out_dir.resolve()}`."
    if len(results) > 1:
        msg += f" This topic was split into {len(results)} reels; all are in the download box."
    if notes:
        msg += "\n\n**Worth a look:** " + " · ".join(notes)
    return gr.update(value=files[0], visible=True), gr.update(value=files, visible=True), msg


# ---------- page ----------

CSS = """
:root, .dark {
  --tr-bg:#0A0908; --tr-surface:#171412; --tr-line:#2E2925; --tr-text:#F7F3EF; --tr-muted:#B3A99F; --tr-orange:#FF7A1A;
}
.gradio-container { max-width: 760px !important; margin: 0 auto !important; font-family: Inter, 'Noto Sans Devanagari', system-ui, sans-serif !important; }
.tr-hero h1 { font-size: 30px; font-weight: 800; margin: 8px 0 4px; }
.tr-hero p { color: var(--tr-muted); margin: 0; font-size: 16px; }
.tr-step { font-size: 13px; font-weight: 700; letter-spacing: .06em; color: var(--tr-orange); margin-top: 12px; }
.tr-big button, button.tr-big { font-size: 18px !important; min-height: 56px !important; font-weight: 700 !important; }
.tr-review { display:flex; flex-direction:column; gap:12px; color: var(--tr-text); }
.tr-kicker { color: var(--tr-muted); font-size: 13px; font-weight: 600; letter-spacing:.04em; text-transform: uppercase; }
.tr-title { font-size: 24px; font-weight: 800; color: var(--accent); margin: 2px 0 8px; }
.tr-chips { display:flex; flex-wrap:wrap; gap:8px; }
.tr-chips span { font-size:13px; font-weight:600; padding:5px 12px; border-radius:999px; background:var(--tr-surface); border:1px solid var(--tr-line); }
.tr-chips .tr-accent { border-color: var(--accent); color: var(--accent); }
.tr-ok { background:#2E1606; color:#FFD3B0; padding:12px 14px; border-radius:12px; font-size:15px; }
.tr-warn { background:#3A1414; color:#FFD0D0; padding:12px 14px; border-radius:12px; font-size:15px; }
.tr-note { background:var(--tr-surface); border:1px solid var(--tr-line); padding:12px 14px; border-radius:12px; font-size:15px; }
.tr-warn ul, .tr-note ul { margin:6px 0 0 18px; padding:0; }
.tr-part { font-weight:800; color: var(--accent); margin-top:6px; }
.tr-line { display:flex; gap:12px; padding:14px; border-radius:14px; background:var(--tr-surface); border:1px solid var(--tr-line); }
.tr-n { flex:none; width:26px; height:26px; border-radius:13px; background:#241F1B; color:var(--tr-orange); font-weight:700; font-size:13px; display:flex; align-items:center; justify-content:center; }
.tr-body { display:flex; flex-direction:column; gap:6px; }
.tr-en { font-size:17px; font-weight:600; line-height:1.4; }
.tr-back { font-size:16px; color:var(--tr-muted); line-height:1.5; }
.tr-src { font-size:13px; color:#8F857C; font-style:italic; }
"""

HEAD = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=Noto+Sans+Devanagari:wght@400;600&display=swap" rel="stylesheet">
<script>
  // Always use the dark (black) look: Gradio switches to dark mode with ?__theme=dark.
  (function () {
    var u = new URL(window.location.href);
    if (u.searchParams.get('__theme') !== 'dark') {
      u.searchParams.set('__theme', 'dark');
      window.location.replace(u.toString());
    }
  })();
</script>
"""

THEME = gr.themes.Base(primary_hue="orange", neutral_hue="stone", font=[gr.themes.GoogleFont("Inter"), "sans-serif"]).set(
    body_background_fill_dark="#0A0908",
    block_background_fill_dark="#171412",
    block_border_color_dark="#2E2925",
    button_primary_background_fill_dark="#FF7A1A",
    button_primary_background_fill_hover_dark="#FF8F3D",
    button_primary_text_color_dark="#1A0A00",
)


def build() -> gr.Blocks:
    with gr.Blocks(title="Teacher-to-Reel") as demo:
        state = gr.State(None)

        gr.HTML('<div class="tr-hero"><h1>Teach your topic</h1>'
                '<p>Pick the topic, then explain it in any language: Hindi, Marathi, English…</p>'
                '<p>कोई भी भाषा चलेगी।</p></div>')

        gr.HTML('<div class="tr-step">STEP 1 · WHAT TOPIC IS IT?</div>')
        subject = gr.Radio(["Maths", "Physics", "Chemistry"], value="Physics", label="Subject")
        with gr.Row():
            chapter = gr.Textbox(label="Chapter", placeholder="e.g. Kinematics")
            subtopic = gr.Textbox(label="Topic", placeholder="e.g. Projectile motion: max height")
        importance = gr.Radio([GOLD_CHOICE, NORMAL_CHOICE], value=NORMAL_CHOICE,
                              label="Is this topic important for JEE? · क्या यह टॉपिक ज़रूरी है?")

        gr.HTML('<div class="tr-step">STEP 2 · YOUR EXPLANATION</div>')
        audio = gr.Audio(sources=["microphone", "upload"], type="filepath", label="🎙 Speak · बोलकर समझाइए")
        with gr.Row():
            notes = gr.File(file_count="multiple", file_types=[".pdf", "image"], label="Upload notes · नोट्स डालिए")
            photos = gr.File(file_count="multiple", file_types=["image"], label="Whiteboard photo · बोर्ड की फ़ोटो")
        with gr.Accordion("Or type your explanation", open=False):
            typed = gr.Textbox(lines=5, show_label=False, placeholder="Type in any language…")

        make_btn = gr.Button("Make my script", variant="primary", elem_classes="tr-big")

        gr.HTML('<div class="tr-step">STEP 3 · CHECK YOUR SCRIPT</div>')
        review = gr.HTML('<p style="color:#B3A99F">Your script will appear here, with each line in your language too.</p>')

        with gr.Group(visible=False) as after:
            approve_btn = gr.Button("Looks right ✓ Make my reel", variant="primary", elem_classes="tr-big")
            with gr.Accordion("Correct something · कुछ बदलना है?", open=False):
                fix_say = gr.Audio(sources=["microphone", "upload"], type="filepath", label="Say what to change · बताइए क्या बदलना है")
                fix_typed = gr.Textbox(lines=2, label="Or type it", placeholder="e.g. line 3 mein …")
                fix_btn = gr.Button("Update the script")
        gr.HTML('<div class="tr-step">STEP 4 · YOUR REEL</div>')
        done_msg = gr.Markdown("Approve the script and your reel appears here. It takes a few minutes.")
        video = gr.Video(label="Your reel", visible=False, height=640)
        download = gr.File(label="Download", visible=False, file_count="multiple")

        make_btn.click(make, [audio, notes, photos, typed, subject, chapter, subtopic, importance], [review, state, after])
        fix_btn.click(correct, [state, fix_say, fix_typed], [review, state, fix_say, fix_typed])
        approve_btn.click(make_video, [state], [video, download, done_msg])
    return demo


demo = build()

if __name__ == "__main__":
    from teacher_reel.config import ENV_FILE

    print(f"Keys file: {ENV_FILE} ({'found' if ENV_FILE.exists() else 'NOT FOUND'})")
    print(f"Claude key: {'loaded' if SETTINGS.anthropic_api_key else 'MISSING'} · ElevenLabs key: {'loaded' if SETTINGS.elevenlabs_api_key else 'MISSING'}")
    password = os.getenv("APP_PASSWORD", "").strip()
    share = "--share" in sys.argv
    if share and not password:
        sys.exit(
            "To share the website with others, first set a password: add a line APP_PASSWORD=yourpassword "
            "to the .env file, save it, and run this again. (Without it, anyone with the link could use your API keys.)"
        )
    if share:
        print("Creating a public link for teachers. It works while this window stays open (up to 1 week).")
    demo.queue(default_concurrency_limit=4).launch(
        # Hosting services such as Render tell the app which port to use.
        server_name="0.0.0.0" if os.getenv("PORT") else None,
        server_port=int(os.getenv("PORT", "7860")),
        share=share,
        theme=THEME,
        css=CSS,
        head=HEAD,
        auth=(lambda _user, pw: pw == password) if password else None,
        auth_message="Teacher-to-Reel · enter any name and the password you were given.",
    )
