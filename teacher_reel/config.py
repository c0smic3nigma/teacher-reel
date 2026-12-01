"""Settings, read from environment variables (or a .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Always read the .env in the project folder, whichever folder the app is started from.
# utf-8-sig also handles files saved by Windows Notepad with a byte-order mark.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(ENV_FILE, override=True, encoding="utf-8-sig")


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    elevenlabs_api_key: str
    claude_model: str
    stt_model: str
    tts_model: str = "eleven_v4"

    # Reel length rules from the style guide.
    target_min_seconds: int = 30
    target_max_seconds: int = 45
    # Average speaking pace of the Anass voice (words per second), before any speed-up.
    words_per_second: float = 2.5


def load_settings() -> Settings:
    return Settings(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", ""),
        claude_model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"),
        stt_model=os.getenv("ELEVENLABS_STT_MODEL", "scribe_v1"),
        tts_model=os.getenv("ELEVENLABS_TTS_MODEL", "eleven_v4"),
    )
