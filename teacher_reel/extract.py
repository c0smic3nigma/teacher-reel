"""Notes (PDF or image) and whiteboard photos -> text, kept in the teacher's own language."""

import base64
import mimetypes
from pathlib import Path

from .models import SourceText
from .prompts import EXTRACT_SYSTEM

IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "description": "Everything written, in reading order, in the original language. "
            "Formulas in plain text (e.g. H = u^2 sin^2(θ) / 2g). Diagrams described briefly in [square brackets].",
        },
        "language": {"type": "string", "description": "Main language of the writing, e.g. Hindi, English, Marathi."},
        "unreadable": {"type": "array", "items": {"type": "string"}, "description": "Parts that could not be read clearly."},
    },
    "required": ["text", "language", "unreadable"],
}


def _file_block(path: Path) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or ""
    data = base64.standard_b64encode(path.read_bytes()).decode()
    if mime == "application/pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": mime, "data": data}}
    if mime in IMAGE_TYPES:
        return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
    raise ValueError(f"Unsupported file type for {path.name}. Use a PDF, JPG, PNG or WEBP.")


def extract(path: str | Path, kind: str, llm) -> SourceText:
    """kind is "notes" or "whiteboard"."""
    p = Path(path)
    content = [
        _file_block(p),
        {"type": "text", "text": f"This is a teacher's {'whiteboard photo' if kind == 'whiteboard' else 'notes'}. Copy out what is written."},
    ]
    out = llm.ask(
        system=EXTRACT_SYSTEM,
        content=content,
        tool_name="report_text",
        tool_description="Report the text written in the teacher's material.",
        schema=EXTRACT_SCHEMA,
    )
    text = out["text"].strip()
    if out.get("unreadable"):
        text += "\n[Could not read: " + "; ".join(out["unreadable"]) + "]"
    return SourceText(kind=kind, label=p.name, text=text, language=out.get("language"))
