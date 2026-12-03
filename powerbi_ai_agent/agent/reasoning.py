"""BI reasoning — computed ONLY from executed query results.

No number here is ever guessed: growth rates, shares, rankings and
running totals are arithmetic on values the agent actually queried.
"""
from __future__ import annotations

import re

from ..dax.generator import generate_dax
from ..dax.measures import MEASURES


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def growth_rate(current, previous) -> float | None:
    if current is None or previous in (None, 0):
        return None
    return (current - previous) / previous * 100


def analyze_results(results: dict, question: str = "") -> dict:
    """Summarise executed tabular results: total, top row, min/max,
    per-row share of total, running total for time series."""
    rows = results.get("rows", [])
    cols = results.get("columns", [])
    if not rows:
        return {"row_count": 0, "message": "The query returned no rows — "
                "there is no data for this question in the model.",
                "columns": cols}
    numeric_idx = [i for i, r in enumerate(rows[0]) if _num(r) is not None]
    out: dict = {"row_count": len(rows), "columns": cols}
    if numeric_idx:
        i = numeric_idx[0]
        values = [_num(r[i]) for r in rows]
        total = sum(v for v in values if v is not None)
        out["total"] = total
        out["max"] = {"row": rows[values.index(max(values))], "value": max(values)}
        out["min"] = {"row": rows[values.index(min(values))], "value": min(values)}
        if len(rows) > 1 and total:
            out["share_of_total"] = [
                {"row": r, "share_pct": round(v / total * 100, 2)}
                for r, v in zip(rows, values) if v is not None]
        # running total when the first column looks like a period
        if len(rows) > 1 and re.match(r"^\d{4}", str(rows[0][0])):
            run, running = [], 0.0
            for r, v in zip(rows, values):
                running += v or 0
                run.append({"period": r[0], "value": v, "running_total": running})
            out["running_total"] = run
    return out


def compare_periods(connector, metric: str, period_a: str, period_b: str,
                    dax_a: str | None = None, dax_b: str | None = None) -> dict:
    """Execute the metric for two periods and compare. period_* are
    years like '2026' / '2025'."""
    def _dax(year: str) -> str:
        return (f"EVALUATE\nROW(\n    \"{metric}\", "
                f"CALCULATE([{metric}], YEAR('Date'[Date]) = {int(year)})\n)")
    res_a = connector.execute_dax(dax_a or _dax(period_a))
    res_b = connector.execute_dax(dax_b or _dax(period_b))
    va, vb = res_a.scalar(), res_b.scalar()
    na, nb = _num(va), _num(vb)
    return {
        "metric": metric,
        "period_a": period_a, "value_a": va,
        "period_b": period_b, "value_b": vb,
        "absolute_change": (na - nb) if na is not None and nb is not None else None,
        "growth_pct": growth_rate(na, nb),
        "dax_a": dax_a or _dax(period_a),
        "dax_b": dax_b or _dax(period_b),
        "source": "executed DAX against the connected model",
    }


def explain_dax(dax: str) -> dict:
    """Plain-language explanation of what a DAX query does."""
    steps: list[str] = []
    if "CALCULATE" in dax:
        steps.append("CALCULATE changes the filter context before evaluating the measure.")
    for m in MEASURES:
        if f"[{m}]" in dax:
            steps.append(f"Uses the existing measure [{m}]: {MEASURES[m]['description']}")
    for fn in ("SUMX", "FILTER", "SAMEPERIODLASTYEAR", "DATEADD", "TOPN",
               "SUMMARIZECOLUMNS", "RELATED", "DIVIDE"):
        if fn in dax:
            steps.append(f"Uses DAX function {fn}.")
    years = re.findall(r"YEAR\('Date'\[Date\]\)\s*=\s*(\d{4})", dax)
    if years:
        steps.append(f"Filtered to year(s): {', '.join(years)}.")
    if "SUMMARIZECOLUMNS" in dax:
        steps.append("Returns one row per group (breakdown).")
    if "TOPN" in dax:
        n = re.search(r"TOPN\((\d+)", dax)
        steps.append(f"Returns only the top {n.group(1) if n else 'N'} rows by the measure.")
    if not steps:
        steps.append("Evaluates a single scalar value from the model.")
    return {"dax": dax, "explanation": steps,
            "read_only": True,
            "executed_against": "the connected Power BI Semantic Model (or local test model)"}
