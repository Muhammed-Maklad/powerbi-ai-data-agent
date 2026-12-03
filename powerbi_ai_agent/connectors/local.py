"""LOCAL TEST MODE connector.

Loads the sample CSVs (data/sample/) into an in-memory DuckDB database
and exposes the SAME metadata API as the Power BI REST connector, so the
whole agent — tools, DAX generation, execution, reasoning, UI — can be
developed and tested with no Power BI credentials at all.

DAX execution is real: the query is validated, translated to SQL by
``dax.translator`` and executed against the loaded tables. No answer is
ever hardcoded.
"""
from __future__ import annotations

import csv
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..dax.measures import MEASURES
from ..dax.translator import translate_dax_to_sql
from ..dax.validator import validate_dax
from .base import BaseConnector, ConnectorError, QueryResult

TABLES = {
    "Sales": {"file": "Sales.csv", "description": "One row per order line."},
    "Products": {"file": "Products.csv", "description": "Product catalogue."},
    "Customers": {"file": "Customers.csv", "description": "Customer master data."},
    "Date": {"file": "Date.csv", "description": "Calendar table, 2024-2026."},
}

RELATIONSHIPS = [
    {"from_table": "Sales", "from_column": "ProductID",
     "to_table": "Products", "to_column": "ProductID",
     "cardinality": "Many to One", "active": True},
    {"from_table": "Sales", "from_column": "CustomerID",
     "to_table": "Customers", "to_column": "CustomerID",
     "cardinality": "Many to One", "active": True},
    {"from_table": "Sales", "from_column": "OrderDate",
     "to_table": "Date", "to_column": "Date",
     "cardinality": "Many to One", "active": True},
]

# column name -> (SQL expression, DAX type)
SCHEMA: dict[str, dict[str, tuple[str, str]]] = {
    "Sales": {
        "OrderID": ("s.OrderID", "Integer"),
        "OrderDate": ("s.OrderDate", "Date"),
        "ProductID": ("s.ProductID", "Text"),
        "CustomerID": ("s.CustomerID", "Text"),
        "Quantity": ("s.Quantity", "Integer"),
        "UnitPrice": ("s.UnitPrice", "Currency"),
        "UnitCost": ("s.UnitCost", "Currency"),
        "Revenue": ("s.Revenue", "Currency"),
        "Cost": ("s.Cost", "Currency"),
        "Profit": ("s.Profit", "Currency"),
    },
    "Products": {
        "ProductID": ("p.ProductID", "Text"),
        "ProductName": ("p.ProductName", "Text"),
        "Category": ("p.Category", "Text"),
        "UnitPrice": ("p.UnitPrice", "Currency"),
        "UnitCost": ("p.UnitCost", "Currency"),
    },
    "Customers": {
        "CustomerID": ("c.CustomerID", "Text"),
        "CustomerName": ("c.CustomerName", "Text"),
        "Segment": ("c.Segment", "Text"),
        "Region": ("c.Region", "Text"),
    },
    "Date": {
        "Date": ('d."Date"', "Date"),
        "Year": ("d.Year", "Integer"),
        "Quarter": ("d.Quarter", "Text"),
        "Month": ("d.Month", "Integer"),
        "MonthName": ("d.MonthName", "Text"),
        "MonthKey": ("d.MonthKey", "Text"),
    },
}


class LocalTabularConnector(BaseConnector):
    """DuckDB-backed local tabular model (sample data)."""

    name = "local"

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        if not (self.data_dir / "Sales.csv").exists():
            raise ConnectorError(
                f"Sample data not found in {self.data_dir}. "
                "Run data/sample/generate_sample_data.py first.")
        import duckdb
        self._duckdb = duckdb
        self._con = duckdb.connect(database=":memory:")
        self._load()
        self._row_counts = {
            t: self._con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            for t in TABLES
        }

    def _load(self) -> None:
        for table, meta in TABLES.items():
            path = self.data_dir / meta["file"]
            # Read header to build an explicit typed table, then COPY.
            with open(path, newline="", encoding="utf-8") as f:
                header = next(csv.reader(f))
            cols = ", ".join(f'"{c}" VARCHAR' for c in header)
            self._con.execute(f'CREATE TABLE "{table}" ({cols})')
            self._con.execute(
                f"COPY \"{table}\" FROM '{path}' (HEADER true, DELIMITER ',')")
        # Cast numeric/date columns to proper types.
        casts = {
            "Sales": {"OrderID": "INTEGER", "OrderDate": "DATE", "Quantity": "INTEGER",
                      "UnitPrice": "DOUBLE", "UnitCost": "DOUBLE",
                      "Revenue": "DOUBLE", "Cost": "DOUBLE", "Profit": "DOUBLE"},
            "Products": {"UnitPrice": "DOUBLE", "UnitCost": "DOUBLE"},
            "Date": {"Date": "DATE", "Year": "INTEGER", "Month": "INTEGER"},
        }
        for table, cols in casts.items():
            for col, typ in cols.items():
                self._con.execute(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{col}" SET DATA TYPE {typ}')

    # -- metadata ---------------------------------------------------------
    def list_tables(self) -> list[dict]:
        return [{"name": t, "description": m["description"],
                 "columns": list(SCHEMA[t]),
                 "row_count": self._row_counts[t]} for t, m in TABLES.items()]

    def get_table_schema(self, table_name: str) -> dict:
        if table_name not in SCHEMA:
            raise ConnectorError(
                f"Table not found: {table_name}. "
                f"Available: {', '.join(SCHEMA)}")
        return {"name": table_name,
                "description": TABLES[table_name]["description"],
                "row_count": self._row_counts[table_name],
                "columns": [{"name": c, "type": typ,
                             "sql": sql}
                            for c, (sql, typ) in SCHEMA[table_name].items()]}

    def get_model_relationships(self) -> list[dict]:
        return list(RELATIONSHIPS)

    def list_measures(self) -> list[dict]:
        return [{"name": n, "dax": m["dax"], "description": m["description"],
                 "format": m["format"]} for n, m in MEASURES.items()]

    def search_model_metadata(self, keyword: str) -> list[dict]:
        kw = (keyword or "").lower()
        hits: list[dict] = []
        for t in self.list_tables():
            if kw in t["name"].lower() or kw in t["description"].lower():
                hits.append({"kind": "table", "name": t["name"],
                             "description": t["description"]})
            for c in SCHEMA[t["name"]]:
                if kw in c.lower():
                    hits.append({"kind": "column", "name": f"{t['name']}[{c}]",
                                 "description": f"Column {c} of {t['name']}"})
        for m in self.list_measures():
            if kw in m["name"].lower() or kw in m["description"].lower():
                hits.append({"kind": "measure", "name": m["name"],
                             "description": m["description"]})
        return hits

    # -- execution ---------------------------------------------------------
    def execute_dax(self, dax: str, timeout_seconds: int = 30,
                    max_rows: int = 1000) -> QueryResult:
        validate_dax(dax, max_rows=max_rows)
        sql, columns = translate_dax_to_sql(dax, SCHEMA)
        started = time.time()
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(self._run_sql, sql, max_rows)
            try:
                rows = fut.result(timeout=timeout_seconds)
            except TimeoutError:
                raise ConnectorError(
                    f"DAX query timed out after {timeout_seconds}s.")
        return QueryResult(columns=columns, rows=rows, dax=dax,
                           duration_ms=(time.time() - started) * 1000)

    def _run_sql(self, sql: str, max_rows: int) -> list[list]:
        cur = self._con.execute(sql)
        rows = cur.fetchmany(max_rows + 1)
        if len(rows) > max_rows:
            raise ConnectorError(
                f"Query returned more than {max_rows} rows "
                f"(result size limit). Narrow the query with TOPN or filters.")
        return [list(r) for r in rows]
