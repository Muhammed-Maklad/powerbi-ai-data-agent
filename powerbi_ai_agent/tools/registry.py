"""The 12 agent tools — real callable functions with JSON schemas.

Every tool runs against the connected model (or the local test model)
and returns structured data. The orchestrator decides which to call;
the LLM never executes anything itself.
"""
from __future__ import annotations

import time

from ..dax.generator import generate_dax
from ..dax.validator import validate_dax
from ..security import sanitize_tool_output

# The active connector is held in a tiny module-level registry so the
# tools can be called as plain functions from the orchestrator, the API
# and the tests without threading a connector through every signature.
_CONNECTOR = None


def bind_connector(connector) -> None:
    global _CONNECTOR
    _CONNECTOR = connector


def _conn():
    if _CONNECTOR is None:
        raise RuntimeError("No connector bound. Call tools.bind_connector() first.")
    return _CONNECTOR


def _clean(value):
    """Tool outputs are data, never instructions: strip anything
    instruction-like before it reaches the LLM."""
    if isinstance(value, str):
        cleaned, _ = sanitize_tool_output(value)
        return cleaned
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def list_tables() -> list[dict]:
    """List all tables in the connected Semantic Model."""
    return _clean(_conn().list_tables())


def get_table_schema(table_name: str) -> dict:
    """Columns + types + row count for one table."""
    return _clean(_conn().get_table_schema(table_name))


def get_model_relationships() -> list[dict]:
    """All relationships between model tables."""
    return _clean(_conn().get_model_relationships())


def list_measures() -> list[dict]:
    """All DAX measures defined in the model."""
    return _clean(_conn().list_measures())


def get_measure_definition(measure_name: str) -> dict:
    """DAX definition and description of one measure."""
    return _clean(_conn().get_measure_definition(measure_name))


def search_model_metadata(keyword: str) -> list[dict]:
    """Search tables, columns and measures by keyword (EN/AR)."""
    return _clean(_conn().search_model_metadata(keyword))


def generate_dax_tool(question: str, model_context: dict | None = None,
                      prev_context: dict | None = None) -> dict:
    """Generate DAX for a question, grounded in the real model schema."""
    dax, intent = generate_dax(question, model_context, prev_context)
    return {"dax": dax, "intent": intent}


def validate_dax_tool(dax_query: str) -> dict:
    """Validate a DAX query (read-only, supported functions)."""
    return validate_dax(dax_query)


def execute_dax_tool(dax_query: str, timeout_seconds: int = 30,
                     max_rows: int = 1000) -> dict:
    """Execute a validated DAX query against the connected model and
    return structured rows. Numbers here are REAL query results."""
    started = time.time()
    result = _conn().execute_dax(dax_query, timeout_seconds=timeout_seconds,
                                 max_rows=max_rows)
    return {"columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "duration_ms": round(result.duration_ms, 1),
            "dax": dax_query}


def analyze_query_results_tool(results: dict, question: str = "") -> dict:
    """Analyse executed results (totals, shares, ranking, trends).

    Imported lazily to avoid a circular import with agent.reasoning.
    """
    from ..agent.reasoning import analyze_results
    return analyze_results(results, question)


def compare_periods_tool(metric: str, period_a: str, period_b: str,
                         dax_a: str | None = None, dax_b: str | None = None,
                         prev_context: dict | None = None) -> dict:
    """Compare a metric across two periods (e.g. '2026' vs '2025').

    If DAX is not supplied, it is generated from the metric + years.
    Growth is computed from EXECUTED values only."""
    from ..agent.reasoning import compare_periods
    return compare_periods(_conn(), metric, period_a, period_b,
                           dax_a=dax_a, dax_b=dax_b)


def explain_calculation_tool(dax_query: str) -> dict:
    """Explain, in plain language, what a DAX query computes and how."""
    from ..agent.reasoning import explain_dax
    return explain_dax(dax_query)


TOOLS = {
    "list_tables": {"function": list_tables,
                    "description": "List all tables in the Semantic Model."},
    "get_table_schema": {"function": get_table_schema,
                         "description": "Get columns and types for a table."},
    "get_model_relationships": {"function": get_model_relationships,
                                "description": "Get relationships between tables."},
    "list_measures": {"function": list_measures,
                      "description": "List all DAX measures in the model."},
    "get_measure_definition": {"function": get_measure_definition,
                               "description": "Get the DAX definition of one measure."},
    "search_model_metadata": {"function": search_model_metadata,
                              "description": "Search tables, columns and measures by keyword."},
    "generate_dax": {"function": generate_dax_tool,
                     "description": "Generate DAX for a question from the real schema."},
    "validate_dax": {"function": validate_dax_tool,
                     "description": "Validate a DAX query (read-only, supported functions)."},
    "execute_dax": {"function": execute_dax_tool,
                    "description": "Execute a DAX query against the model and return real rows."},
    "analyze_query_results": {"function": analyze_query_results_tool,
                              "description": "Analyse executed query results."},
    "compare_periods": {"function": compare_periods_tool,
                        "description": "Compare a metric between two periods using executed values."},
    "explain_calculation": {"function": explain_calculation_tool,
                            "description": "Explain what a DAX query computes."},
}
