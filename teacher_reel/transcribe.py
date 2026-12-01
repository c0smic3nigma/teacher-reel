"""Teacher's voice -> text, with the spoken language detected automatically.

Uses ElevenLabs Speech-to-Text. No language is passed in, so ElevenLabs works
out which language the teacher spoke (Hindi, Marathi, English, mixed, ...).
"""

from pathlib import Path

import requests

from .models import SourceText

STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"

# ElevenLabs returns ISO 639 codes. Names are what we show the teacher.
LANGUAGE_NAMES = {
    "en": "English", "eng": "English",
    "hi": "Hindi", "hin": "Hindi",
    "mr": "Marathi", "mar": "Marathi",
    "gu": "Gujarati", "guj": "Gujarati",
    "bn": "Bengali", "ben": "Bengali",
    "ta": "Tamil", "tam": "Tamil",
    "te": "Telugu", "tel": "Telugu",
    "kn": "Kannada", "kan": "Kannada",
    "ml": "Malayalam", "mal": "Malayalam",
    "pa": "Punjabi", "pan": "Punjabi",
    "ur": "Urdu", "urd": "Urdu",
    "or": "Odia", "ori": "Odia", "ory": "Odia",
    "as": "Assamese", "asm": "Assamese",
}


def language_name(code: str | None) -> str:
    if not code:
        return "Unknown"
    return LANGUAGE_NAMES.get(code.lower(), code)


def transcribe(audio_path: str | Path, api_key: str, model_id: str = "scribe_v1", timeout: int = 300) -> SourceText:
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY is missing. Add it to your .env file.")
    path = Path(audio_path)
    with path.open("rb") as f:
        resp = requests.post(
            STT_URL,
            headers={"xi-api-key": api_key},
            data={"model_id": model_id, "tag_audio_events": "false"},
            files={"file": (path.name, f)},
            timeout=timeout,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"ElevenLabs speech-to-text failed ({resp.status_code}): {resp.text[:300]}")
    data = resp.json()
    text = (data.get("text") or "").strip()
    if not text:
        raise RuntimeError("No speech was found in the recording.")
    return SourceText(kind="voice", label=path.name, text=text, language=language_name(data.get("language_code")))
