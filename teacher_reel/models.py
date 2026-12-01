"""Data shapes passed between the steps."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class SourceText(BaseModel):
    """One piece of the teacher's material, as text."""

    kind: Literal["voice", "notes", "whiteboard"]
    label: str  # e.g. file name
    text: str
    language: Optional[str] = None  # language name, e.g. "Hindi"


class TopicInfo(BaseModel):
    subject: Literal["Maths", "Physics", "Chemistry"]
    chapter: str
    subtopic: str
    important: bool = False  # True = gold card style


class ScriptLine(BaseModel):
    n: int
    part: int = 1  # reel number when a topic is split into two reels
    role: Literal["header", "teach", "recap", "summary"]
    en: str  # the English line that will be spoken and captioned
    source: str  # the teacher's own words this line comes from, verbatim
    back: Optional[str] = None  # back-translation into the teacher's language


class Flag(BaseModel):
    """Something the script writer noticed but did NOT change. The teacher decides."""

    kind: Literal["possible_error", "untaught_term", "unclear", "too_long", "other"]
    note: str


class Script(BaseModel):
    topic: TopicInfo
    teacher_language: str
    lines: list[ScriptLine]
    parts: int = 1
    est_seconds: list[float] = Field(default_factory=list)  # one per part
    flags: list[Flag] = Field(default_factory=list)


class CheckIssue(BaseModel):
    line: Optional[int] = None  # None = about the whole script
    problem: Literal["added", "changed_meaning", "missing_key_point", "order_changed"]
    detail: str


class FaithCheck(BaseModel):
    passed: bool
    issues: list[CheckIssue] = Field(default_factory=list)
