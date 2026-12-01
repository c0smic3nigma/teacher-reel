"""English script -> Anass voiceover, with the start and end time of every script line.

ElevenLabs "text-to-speech with timestamps" returns the audio plus the time each
character is spoken. We join a part's lines into one text (so the voice flows
naturally), then map the character times back to line boundaries.
"""

import base64
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import requests

from .models import ScriptLine

TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
ANASS_VOICE_ID = "IXzIzGGcY9pbRlP9ETkI"  # "Anass – Clear, Friendly Tech Explainer" (style guide)
MAX_SPEEDUP = 1.12  # style guide: speed up by at most 1.12x


@dataclass
class LineTiming:
    n: int
    start: float
    end: float


@dataclass
class Voiceover:
    audio_path: Path
    duration: float
    timings: list[LineTiming]
    speed: float = 1.0


def _post_tts(text: str, api_key: str, voice_id: str, model_id: str) -> dict:
    resp = requests.post(
        TTS_URL.format(voice_id=voice_id),
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        json={"text": text, "model_id": model_id, "output_format": "mp3_44100_128"},
        timeout=180,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"ElevenLabs voice failed ({resp.status_code}): {resp.text[:300]}")
    return resp.json()


def line_timings(lines: list[ScriptLine], alignment: dict, joiner: str = " ") -> list[LineTiming]:
    """Map character-level times to each line, given the lines were joined with `joiner`."""
    starts = alignment["character_start_times_seconds"]
    ends = alignment["character_end_times_seconds"]
    total = len(starts)
    out, pos = [], 0
    for l in lines:
        first = min(pos, total - 1)
        last = min(pos + len(l.en) - 1, total - 1)
        out.append(LineTiming(n=l.n, start=float(starts[first]), end=float(ends[last])))
        pos += len(l.en) + len(joiner)
    # Each line holds the screen until the next one starts; the last line ends with the audio.
    for a, b in zip(out, out[1:]):
        a.end = b.start
    return out


def audio_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def speed_up(src: Path, dst: Path, factor: float) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-filter:a", f"atempo={factor:.4f}", str(dst)], check=True)


def make_voiceover(
    lines: list[ScriptLine],
    out_dir: Path,
    api_key: str,
    model_id: str,
    voice_id: str = ANASS_VOICE_ID,
    max_seconds: float = 45.0,
    tts=_post_tts,
) -> Voiceover:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg was not found. Install it and make sure the 'ffmpeg' command works in PowerShell.")
    out_dir.mkdir(parents=True, exist_ok=True)
    text = " ".join(l.en for l in lines)
    data = tts(text, api_key, voice_id, model_id)
    raw = out_dir / "voice_raw.mp3"
    raw.write_bytes(base64.b64decode(data["audio_base64"]))
    alignment = data.get("alignment") or data.get("normalized_alignment")
    timings = line_timings(lines, alignment)

    duration = audio_duration(raw)
    speed = 1.0
    final = out_dir / "voice.mp3"
    if duration > max_seconds:
        speed = min(MAX_SPEEDUP, duration / max_seconds)
        speed_up(raw, final, speed)
        timings = [LineTiming(t.n, t.start / speed, t.end / speed) for t in timings]
        duration = duration / speed
    else:
        shutil.copyfile(raw, final)
    timings[-1].end = max(timings[-1].end, duration)
    return Voiceover(audio_path=final, duration=duration, timings=timings, speed=speed)
