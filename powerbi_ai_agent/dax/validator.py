"""DAX validation: read-only allowlist + structural checks.

Runs before any execution, on every connector. Raises SecurityError on
violation; the orchestrator surfaces the message to the user and, for a
repairable query, retries generation once.
"""
from __future__ import annotations

import re

from ..security import SecurityError, check_dax_is_read_only

# Functions the generator / local translator may use. Anything else is
# rejected as unsupported (not silently executed).
ALLOWED_FUNCTIONS = {
    "CALCULATE", "FILTER", "SUM", "SUMX", "AVERAGE", "AVERAGEX", "MIN", "MAX",
    "COUNT", "COUNTROWS", "DISTINCTCOUNT", "DIVIDE", "RELATED", "RELATEDTABLE",
    "YEAR", "MONTH", "QUARTER", "DATEADD", "SAMEPERIODLASTYEAR", "DATESYTD",
    "TOPN", "SUMMARIZECOLUMNS", "ROW", "EVALUATE", "VALUES", "ALL", "SELECTEDVALUE",
    "IF", "SWITCH", "AND", "OR", "NOT", "ABS", "ROUND", "FORMAT",
}

MAX_ROWS_DEFAULT = 1000


class UnsupportedDAXError(ValueError):
    """DAX is read-only and well-formed but uses a pattern the local
    translator cannot execute. Never fake a result — surface this."""


def validate_dax(dax: str, max_rows: int = MAX_ROWS_DEFAULT) -> dict:
    """Validate a DAX query. Returns a report dict; raises on failure."""
    check_dax_is_read_only(dax)
    text = dax.strip()
    if text.count("(") != text.count(")"):
        raise SecurityError("Unbalanced parentheses in DAX query.")
    if text.count("[") != text.count("]"):
        raise SecurityError("Unbalanced square brackets in DAX query.")
    funcs = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", text))
    unknown = {f for f in funcs if f.upper() not in ALLOWED_FUNCTIONS}
    if unknown:
        raise UnsupportedDAXError(
            f"Unsupported DAX function(s): {', '.join(sorted(unknown))}. "
            f"Supported subset: see docs/DAX_SUPPORT.md"
        )
    return {
        "valid": True,
        "read_only": True,
        "functions_used": sorted(f.upper() for f in funcs),
        "max_rows": max_rows,
        "length": len(text),
    }
