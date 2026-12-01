"""Independent faithfulness check: did the script add, change, drop or reorder anything?

This is a separate Claude call from the writer, so the script isn't grading itself.
"""

from .models import CheckIssue, FaithCheck, Script, SourceText
from .prompts import CHECK_SYSTEM
from .script_writer import material_block

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": ["integer", "null"], "description": "Script line number, or null for the whole script."},
                    "problem": {"type": "string", "enum": ["added", "changed_meaning", "missing_key_point", "order_changed"]},
                    "detail": {"type": "string"},
                },
                "required": ["line", "problem", "detail"],
            },
        },
        "passed": {"type": "boolean"},
    },
    "required": ["issues", "passed"],
}


def check_script(script: Script, sources: list[SourceText], llm) -> FaithCheck:
    numbered = "\n".join(f"{l.n}. [{l.role}] {l.en}" for l in script.lines)
    prompt = (
        f"Teacher's original material:\n\n{material_block(sources)}\n\n"
        f"Reel script (English):\n{numbered}\n\nReview it by calling report_check."
    )
    out = llm.ask(
        system=CHECK_SYSTEM,
        content=prompt,
        tool_name="report_check",
        tool_description="Report every faithfulness issue found.",
        schema=CHECK_SCHEMA,
    )
    issues = [CheckIssue(**i) for i in out.get("issues", [])]
    # Never trust "passed" if issues were listed.
    return FaithCheck(passed=bool(out.get("passed")) and not issues, issues=issues)
