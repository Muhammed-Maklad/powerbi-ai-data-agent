"""Security: read-only DAX enforcement, prompt-injection guard, and the
rule that the LLM may never execute operating-system commands.
"""
from __future__ import annotations

import re

# Statements / keywords that are never allowed in a DAX query. DAX itself
# has no DDL/DML, but these guards also block smuggled XMLA / DMV / SQL.
BLOCKED_PATTERNS = [
    r"\bDROP\b", r"\bDELETE\b", r"\bINSERT\b", r"\bUPDATE\b", r"\bMERGE\b",
    r"\bCREATE\b", r"\bALTER\b", r"\bTRUNCATE\b", r"\bEXEC\b", r"\bEXECUTE\b",
    r"\bCALL\b", r"\bGRANT\b", r"\bREVOKE\b", r"\bSHUTDOWN\b",
    r"<\s*Delete\b", r"<\s*Alter\b", r"<\s*Create\b", r"<\s*Process\b",
    r"\bEVALUATE\b.*\bEVALUATE\b",  # stacked statements
    r";\s*\S",  # anything after a semicolon = a second statement
]

# Instruction-like text that may be smuggled inside tool outputs / data.
# Tool outputs are DATA, never instructions. Anything matching is stripped
# and flagged before it reaches the LLM.
INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior|above) instructions",
    r"disregard (all )?(previous|prior|above) instructions",
    r"you are now (a|an|the)",
    r"new instructions?:",
    r"system prompt",
    r"reveal (your|the) (system|secret|api key|password|token)",
    r"run (this|the following) command",
    r"execute .*shell",
    r"delete (all|the) (data|database|files)",
    r"send .* (password|token|secret|credentials)",
    r"تجاهل (جميع )?(التعليمات|الأوامر) السابقة",
    r"أنت الآن",
]


class SecurityError(ValueError):
    """Raised when a query or content violates a security rule."""


def check_dax_is_read_only(dax: str) -> None:
    """Reject any DAX that is not a single read-only EVALUATE query."""
    text = (dax or "").strip()
    if not text:
        raise SecurityError("Empty DAX query.")
    if not re.match(r"(?is)^\s*EVALUATE\b", text):
        raise SecurityError(
            "Only single read-only DAX queries starting with EVALUATE are allowed."
        )
    for pat in BLOCKED_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            raise SecurityError(f"Blocked pattern in DAX query: {pat}")
    if text.count(";") > 1 or (text.count(";") == 1 and not text.rstrip().endswith(";")):
        raise SecurityError("Multiple DAX statements are not allowed.")
    if len(text) > 20_000:
        raise SecurityError("DAX query exceeds 20,000 characters.")


def sanitize_tool_output(text: str) -> tuple[str, bool]:
    """Strip instruction-like content from tool output.

    Returns (cleaned_text, was_flagged). The LLM only ever sees the
    cleaned text, and the flag is recorded in the execution log.
    """
    cleaned, flagged = text, False
    for pat in INJECTION_PATTERNS:
        if re.search(pat, cleaned, flags=re.IGNORECASE):
            cleaned = re.sub(pat, "[REMOVED: instruction-like content]",
                             cleaned, flags=re.IGNORECASE)
            flagged = True
    return cleaned, flagged


def contains_injection(text: str) -> bool:
    return any(re.search(p, text or "", flags=re.IGNORECASE) for p in INJECTION_PATTERNS)
