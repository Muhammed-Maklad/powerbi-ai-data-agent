"""Measure registry: the canonical DAX measures of the model.

The local connector and the DAX generator both read this registry, so a
measure is defined once and reused everywhere — the agent never invents
a measure name. Each measure carries its DAX definition and the SQL
expression the local translator uses to compute it from the sample tables.
"""
from __future__ import annotations

MEASURES: dict[str, dict] = {
    "Total Revenue": {
        "dax": "SUM('Sales'[Revenue])",
        "sql": "SUM(s.Revenue)",
        "description": "Sum of Sales[Revenue].",
        "format": "currency",
    },
    "Total Cost": {
        "dax": "SUM('Sales'[Cost])",
        "sql": "SUM(s.Cost)",
        "description": "Sum of Sales[Cost].",
        "format": "currency",
    },
    "Total Profit": {
        "dax": "SUM('Sales'[Profit])",
        "sql": "SUM(s.Profit)",
        "description": "Total Revenue minus Total Cost.",
        "format": "currency",
    },
    "Profit Margin": {
        "dax": "DIVIDE([Total Profit], [Total Revenue])",
        "sql": "SUM(s.Profit) / NULLIF(SUM(s.Revenue), 0)",
        "description": "Total Profit / Total Revenue.",
        "format": "percent",
    },
    "Total Quantity": {
        "dax": "SUM('Sales'[Quantity])",
        "sql": "SUM(s.Quantity)",
        "description": "Total units sold.",
        "format": "integer",
    },
    "Order Count": {
        "dax": "DISTINCTCOUNT('Sales'[OrderID])",
        "sql": "COUNT(DISTINCT s.OrderID)",
        "description": "Number of distinct orders.",
        "format": "integer",
    },
    "Avg Order Value": {
        "dax": "DIVIDE([Total Revenue], [Order Count])",
        "sql": "SUM(s.Revenue) / NULLIF(COUNT(DISTINCT s.OrderID), 0)",
        "description": "Total Revenue / Order Count.",
        "format": "currency",
    },
}

# English + Arabic keyword -> measure name. Used by the intent parser and
# by generate_dax so the agent reuses an existing measure instead of
# re-deriving it from raw columns.
MEASURE_KEYWORDS: dict[str, str] = {
    "revenue": "Total Revenue", "sales": "Total Revenue", "turnover": "Total Revenue",
    "الإيرادات": "Total Revenue", "المبيعات": "Total Revenue", "الايرادات": "Total Revenue",
    "profit": "Total Profit", "الربح": "Total Profit", "الأرباح": "Total Profit",
    "margin": "Profit Margin", "هامش الربح": "Profit Margin", "الهامش": "Profit Margin",
    "cost": "Total Cost", "التكلفة": "Total Cost", "التكاليف": "Total Cost",
    "quantity": "Total Quantity", "units": "Total Quantity", "الكمية": "Total Quantity",
    "orders": "Order Count", "order count": "Order Count", "الطلبات": "Order Count",
    "avg order": "Avg Order Value", "average order": "Avg Order Value",
    "متوسط قيمة الطلب": "Avg Order Value",
}


def find_measure(question: str) -> str | None:
    """Best matching existing measure for a question, or None."""
    q = (question or "").lower()
    best, best_len = None, 0
    for kw, measure in MEASURE_KEYWORDS.items():
        if kw.lower() in q and len(kw) > best_len:
            best, best_len = measure, len(kw)
    return best or "Total Revenue"  # revenue is the default headline metric
