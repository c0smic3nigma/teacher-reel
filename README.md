---
title: Teacher-to-Reel
emoji: 🎬
colorFrom: yellow
colorTo: gray
sdk: gradio
sdk_version: 6.32.0
python_version: "3.11"
app_file: app.py
pinned: false
---

# Teacher-to-Reel

**Website:** opens from your Hugging Face Space (`huggingface.co/spaces/<your-username>/teacher-reel`). Every push to `main` on GitHub publishes it automatically.

Turns a teacher's own explanation (voice in any language, notes, or a whiteboard photo) into a short English script for a faceless JEE reel. The script keeps the teacher's points, examples, tricks and order, and never adds its own.

This is **step 1** of the prototype: teacher's material in, checked script out. Turning the script into a video (Manim, the ElevenLabs voice, captions) comes next.

## How it works

1. **Understand the input**
   - Voice: ElevenLabs Speech-to-Text. The language is detected automatically, so there is no language menu.
   - Notes (PDF or image) and whiteboard photos: Claude copies out what is written, in the teacher's language.
2. **Write the script.** Claude writes an English script under strict rules (`teacher_reel/prompts.py`). It can translate, trim filler, add a header and a recap of the teacher's own points. It cannot add facts, examples or tricks, swap the teacher's method, reorder it or correct it. Every line carries the teacher's exact words it came from. If the content won't fit in 30–45 s, it is split into two reels rather than cut.
3. **Check faithfulness.** A separate Claude call compares the script with the teacher's material and reports anything added, changed, missing or reordered. If it finds problems, the script is fixed once automatically and checked again. Anything left over is shown to the teacher.
4. **Back-translate.** Each English line is translated back into the teacher's language, by a call that never sees the teacher's original words, so the teacher sees what the English really says.
5. **Teacher correction.** The teacher says or types what to change, and only that part is rewritten.

Things the writer notices but must not change (a possible mistake, a term students may not have learned yet) are listed as notes for the teacher.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # then add ANTHROPIC_API_KEY and ELEVENLABS_API_KEY
```

## Use

```bash
# From a voice recording
python -m teacher_reel script --audio lesson.m4a \
  --subject Physics --chapter Kinematics --subtopic "Projectile motion: max height" --important

# From notes and a whiteboard photo
python -m teacher_reel script --notes notes.pdf --photo board.jpg \
  --subject Chemistry --chapter "Chemical Bonding" --subtopic "Ionic bond"

# From typed text (a sample Hindi explanation is included)
python -m teacher_reel script --text @samples/projectile_hindi.txt \
  --subject Physics --chapter Kinematics --subtopic "Projectile motion: max height" --important

# Teacher correction, spoken or typed
python -m teacher_reel correct out/projectile-motion-max-height --say fix.m4a
python -m teacher_reel correct out/projectile-motion-max-height --text "line 3 mein ..."
```

Each run saves to `out/<subtopic>/`:
- `review.md`: what the teacher checks. Each English line, its back-translation and the teacher's own words, plus the check result and notes.
- `script.json`: the script for the video step.
- `sources.json`: the teacher's material as text.

## Settings

| Variable | Default | |
|---|---|---|
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | Model for writing, checking and translating |
| `ELEVENLABS_STT_MODEL` | `scribe_v1` | ElevenLabs speech-to-text model |

## Tests

```bash
python -m pytest
```

The tests use a fake Claude, so they need no keys.
