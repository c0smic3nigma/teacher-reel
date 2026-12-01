# Teacher-to-Reel

**Website:** run `python app.py` and open http://127.0.0.1:7860. (It can also be hosted on Render; see `render.yaml`.)

Turns a teacher's own explanation (voice in any language, notes, or a whiteboard photo) into a short English script for a faceless JEE reel. The script keeps the teacher's points, examples, tricks and order, and never adds its own.

It has two steps:
1. **Script:** teacher's material in, checked English script out.
2. **Reel:** approved script in, finished 1080×1920 MP4 out (Anass voice, Manim animation, burned-in captions).

## How it works

1. **Understand the input**
   - Voice: ElevenLabs Speech-to-Text. The language is detected automatically, so there is no language menu.
   - Notes (PDF or image) and whiteboard photos: Claude copies out what is written, in the teacher's language.
2. **Write the script.** Claude writes an English script under strict rules (`teacher_reel/prompts.py`). It can translate, trim filler, add a header and a recap of the teacher's own points. It cannot add facts, examples or tricks, swap the teacher's method, reorder it or correct it. Every line carries the teacher's exact words it came from. If the content won't fit in 30–45 s, it is split into two reels rather than cut.
3. **Check faithfulness.** A separate Claude call compares the script with the teacher's material and reports anything added, changed, missing or reordered. If it finds problems, the script is fixed once automatically and checked again. Anything left over is shown to the teacher.
4. **Back-translate.** Each English line is translated back into the teacher's language, by a call that never sees the teacher's original words, so the teacher sees what the English really says.
5. **Teacher correction.** The teacher says or types what to change, and only that part is rewritten.

Things the writer notices but must not change (a possible mistake, a term students may not have learned yet) are listed as notes for the teacher.

## Making the reel

1. **Voice.** ElevenLabs reads each reel's lines in the Anass voice and returns when every character is spoken, so each line's start and end time is known. If a reel runs over 45 s it is sped up, by at most 1.12×.
2. **Drawings.** Claude writes the Manim drawing for each line (`teacher_reel/prompts.py`, VISUALS_SYSTEM): colours tied to meaning, correct physics and chemistry, nothing the line doesn't say, and no LaTeX.
3. **Safety check.** Each drawing is checked before it runs: no imports, file access or LaTeX. Problems go back to Claude to fix.
4. **Fixed template.** `teacher_reel/reel_template.py` draws what must always be right: black background, header, gold card and "★ MUST-KNOW FOR JEE" badge for important topics, and captions timed to the voice with keywords coloured to match the drawings.
5. **Render.** Manim renders the scene with the voice. If a drawing crashes or runs too long, the reel still finishes, Claude fixes that line, and it renders once more. Videos are saved in `out/<topic>/reel.mp4`, with `reel_scene.py` kept so you can tweak and re-render by hand.

Needs Manim and FFmpeg installed. Install the Inter font for the exact look; without it Manim uses a default font.

## Setup

```bash
pip install -r requirements.txt
copy .env.example .env   (Mac/Linux: cp .env.example .env)   # then add ANTHROPIC_API_KEY and ELEVENLABS_API_KEY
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
