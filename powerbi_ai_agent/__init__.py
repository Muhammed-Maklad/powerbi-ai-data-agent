"""Power BI AI Data Analyst Agent — a tool-using agent that discovers a
Power BI Semantic Model, generates DAX from the real schema, executes it
against the model, and answers from executed results only.

Never invents numbers: every figure in an answer comes from a query the
agent actually executed (local DuckDB test mode, Power BI REST API, or
XMLA), and the executed DAX is shown with the answer.
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
