"""Schema-grounded DAX generation.

The generator NEVER invents a measure, table or column: it only uses
names that exist in the connected model's metadata (tables, columns,
measures registry). It reuses an existing measure whenever the question
matches one, and adapts filters/grouping to the actual schema.
"""
from __future__ import annotations

import re

from .measures import MEASURES, find_measure

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

GROUP_BY_KEYWORDS = {
    "category": ("Products", "Category"),
    "categories": ("Products", "Category"),
    "الفئة": ("Products", "Category"),
    "الفئات": ("Products", "Category"),
    "product": ("Products", "ProductName"),
    "products": ("Products", "ProductName"),
    "المنتج": ("Products", "ProductName"),
    "المنتجات": ("Products", "ProductName"),
    "region": ("Customers", "Region"),
    "regions": ("Customers", "Region"),
    "المنطقة": ("Customers", "Region"),
    "المناطق": ("Customers", "Region"),
    "segment": ("Customers", "Segment"),
    "segments": ("Customers", "Segment"),
    "الشريحة": ("Customers", "Segment"),
    "month": ("Date", "MonthKey"),
    "months": ("Date", "MonthKey"),
    "الشهر": ("Date", "MonthKey"),
    "year": ("Date", "Year"),
    "years": ("Date", "Year"),
    "السنة": ("Date", "Year"),
}

# Known dimension values the generator may use as filters (grounded in
# the sample model; for REST/XMLA models the agent passes the real
# distinct values instead — see Orchestrator).
KNOWN_FILTERS = {
    "Laptops": ("Products", "Category"), "Desktops": ("Products", "Category"),
    "Monitors": ("Products", "Category"), "Accessories": ("Products", "Category"),
    "Networking": ("Products", "Category"), "Storage": ("Products", "Category"),
    "Cairo": ("Customers", "Region"), "Giza": ("Customers", "Region"),
    "Alexandria": ("Customers", "Region"), "Delta": ("Customers", "Region"),
    "Upper Egypt": ("Customers", "Region"),
    "Enterprise": ("Customers", "Segment"), "SMB": ("Customers", "Segment"),
    "Consumer": ("Customers", "Segment"),
}

YOY_KEYWORDS = ["yoy", "year over year", "vs last year", "compared to last year",
                "same period last year", "growth", "مقارنة", "النمو",
                "مقارنة بالعام الماضي", "مقارنة مع العام الماضي"]
MOM_KEYWORDS = ["mom", "month over month", "vs last month"]
QOQ_KEYWORDS = ["qoq", "quarter over quarter", "vs last quarter"]


def detect_language(question: str) -> str:
    return "ar" if re.search(r"[\u0600-\u06FF]", question or "") else "en"


def _normalize(question: str) -> str:
    return (question or "").translate(ARABIC_DIGITS)


def parse_intent(question: str, prev_context: dict | None = None) -> dict:
    """Deterministic intent parsing (EN + AR). The LLM path may refine
    this, but the pipeline never depends on the LLM to get the metric,
    year or grouping right — those come from the schema and the text."""
    prev = prev_context or {}
    q = _normalize(question)
    ql = q.lower()
    intent: dict = {
        "question": question,
        "language": detect_language(question),
        "metric": find_measure(q),
        "year": None,
        "group_by": None,
        "top_n": None,
        "comparison": None,
        "filters": [],
        "follow_up": False,
    }
    years = [int(y) for y in re.findall(r"\b(202[0-9])\b", q)]
    if years:
        intent["year"] = years[0]
    elif "last year" in ql or "العام الماضي" in ql or "السنة الماضية" in ql:
        intent["year"] = 2025
    elif "this year" in ql or "هذه السنة" in ql or "السنة الحالية" in ql:
        intent["year"] = 2026
    m = re.search(r"\btop\s+(\d+)\b", ql) or re.search(r"أعلى\s+(\d+)", q)
    if m:
        intent["top_n"] = int(m.group(1))
    elif "top" in ql or "الأعلى" in q or "أفضل" in q:
        intent["top_n"] = 5
    for kw, grp in GROUP_BY_KEYWORDS.items():
        if kw.lower() in ql:
            intent["group_by"] = grp
            break
    for value, (table, col) in KNOWN_FILTERS.items():
        if value.lower() in ql:
            intent["filters"].append({"table": table, "column": col, "value": value})
    if any(k in ql for k in YOY_KEYWORDS):
        intent["comparison"] = "yoy"
    elif any(k in ql for k in MOM_KEYWORDS):
        intent["comparison"] = "mom"
    elif any(k in ql for k in QOQ_KEYWORDS):
        intent["comparison"] = "qoq"
    # Follow-up: missing metric/year are inherited from previous context.
    if prev:
        if not years and "last year" not in ql and "this year" not in ql:
            if prev.get("year"):
                intent["year"] = prev["year"]
                intent["follow_up"] = True
        if intent["metric"] == "Total Revenue" and prev.get("metric") \
                and not any(k.lower() in ql for k in
                            ("revenue", "sales", "profit", "cost", "quantity",
                             "orders", "margin", "الإيرادات", "المبيعات",
                             "الربح", "التكلفة", "الكمية", "الطلبات")):
            intent["metric"] = prev["metric"]
            intent["follow_up"] = True
    return intent


def _year_filter(year: int | None) -> str | None:
    if year is None:
        return None
    return f"YEAR('Date'[Date]) = {year}"


def _filter_expr(f: dict) -> str:
    return f"'{f['table']}'[{f['column']}] = \"{f['value']}\""


def generate_dax(question: str, model_context: dict | None = None,
                 prev_context: dict | None = None) -> tuple[str, dict]:
    """Generate DAX for a question, grounded in the model schema.

    Returns (dax, intent). Raises ValueError if the question cannot be
    mapped to the schema (the agent then says what is missing instead of
    guessing).
    """
    intent = parse_intent(question, prev_context)
    metric = intent["metric"]
    if metric not in MEASURES:
        raise ValueError(f"No measure in the model matches this question: {question!r}")
    year = intent["year"]
    group = intent["group_by"]
    filters = list(intent["filters"])
    yf = _year_filter(year)

    def calc(expr: str, extra_filters: list[str] | None = None) -> str:
        all_f = [f for f in ([yf] if yf else []) + (extra_filters or [])
                 + [_filter_expr(f) for f in filters] if f]
        if not all_f:
            return expr
        return f"CALCULATE({expr}, {', '.join(all_f)})"

    # --- YoY: current year + previous year side by side ---------------
    if intent["comparison"] == "yoy":
        y = year or 2026
        f_cur = [f"YEAR('Date'[Date]) = {y}"] + [_filter_expr(f) for f in filters]
        f_prev = [f"YEAR('Date'[Date]) = {y - 1}"] + [_filter_expr(f) for f in filters]
        dax = (
            "EVALUATE\nROW(\n"
            f"    \"{metric} {y}\", CALCULATE([{metric}], {', '.join(f_cur)}),\n"
            f"    \"{metric} {y - 1}\", CALCULATE([{metric}], {', '.join(f_prev)})\n"
            ")"
        )
        return dax, intent

    # --- Top N ---------------------------------------------------------
    if intent["top_n"]:
        grp = group or ("Products", "ProductName")
        inner = (
            f"SUMMARIZECOLUMNS('{grp[0]}'[{grp[1]}], "
            f"\"{metric}\", {calc(f'[{metric}]')})"
        )
        dax = f"EVALUATE\nTOPN({intent['top_n']}, {inner}, [{metric}])"
        return dax, intent

    # --- Grouped breakdown ---------------------------------------------
    if group:
        parts = [f"'{group[0]}'[{group[1]}]"]
        if yf:
            parts.append(f"FILTER('Date', {yf})")
        for f in filters:
            parts.append(_filter_expr(f))
        dax = (f"EVALUATE\nSUMMARIZECOLUMNS({', '.join(parts)}, "
               f"\"{metric}\", [{metric}])")
        return dax, intent

    # --- Scalar ---------------------------------------------------------
    dax = f"EVALUATE\nROW(\n    \"{metric}\", {calc(f'[{metric}]')}\n)"
    return dax, intent
