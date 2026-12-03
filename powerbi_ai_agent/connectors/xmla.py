"""XMLA endpoint + Power BI Desktop local-model connectors.

XMLA (Analysis Services protocol) is available on Power BI Premium /
Premium Per User / Fabric capacities, when the tenant setting
"XMLA read/write" is enabled. It gives full model metadata (DMVs) and
DAX execution via ADOMD.NET / MSOLAP.

Status: implemented as a connector class with clear behaviour —
- if `pyadomd` is installed, it connects and executes real DAX;
- if not, it raises NotSupportedError telling the user exactly what to
  install (pyadomd + Microsoft ADOMD.NET / MSOLAP provider, Windows).
Live verification is PENDING a Premium/Fabric capacity + credentials.

Desktop (Power BI Desktop running locally) exposes a local Analysis
Services instance on a dynamic localhost port. `detect_desktop_port()`
scans the well-known range; a full connection then goes through the
same XMLA path. Windows-only; documented here, detection implemented,
live verification PENDING a Windows machine with Desktop running.
"""
from __future__ import annotations

import socket

from ..dax.validator import validate_dax
from .base import BaseConnector, ConnectorError, NotSupportedError, QueryResult


def detect_desktop_port(start: int = 50000, end: int = 60000,
                        timeout: float = 0.05) -> int | None:
    """Scan localhost for a listening Analysis Services port (Power BI
    Desktop). Returns the first open port or None. Power BI Desktop
    picks a dynamic port in this range per session."""
    for port in range(start, end + 1):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout):
                return port
        except OSError:
            continue
    return None


class XmlaConnector(BaseConnector):
    """XMLA endpoint connector (Premium / Fabric capacities)."""

    name = "xmla"

    def __init__(self, endpoint: str, dataset: str, access_token: str = ""):
        if not endpoint or not dataset:
            raise ConnectorError(
                "XmlaConnector needs PBI_XMLA_ENDPOINT "
                "(e.g. powerbi://api.powerbi.com/v1.0/myorg/<workspace>) "
                "and PBI_DATASET_ID.")
        self.endpoint = endpoint
        self.dataset = dataset
        self.access_token = access_token

    def _connect(self):
        try:
            from pyadomd import Pyadomd
        except ImportError as e:
            raise NotSupportedError(
                "XMLA requires the pyadomd package and the Microsoft ADOMD.NET "
                "/ MSOLAP OLE DB provider (Windows). Install with: "
                "pip install pyadomd — then install the MSOLAP provider from "
                "Microsoft. See docs/POWERBI_SETUP.md.") from e
        conn_str = (
            f"Data Source={self.endpoint};Initial Catalog={self.dataset};"
        )
        if self.access_token:
            conn_str += f"Password={self.access_token};"
        return Pyadomd(conn_str)

    def _dmv(self, query: str) -> QueryResult:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(query)
            columns = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchall()]
        return QueryResult(columns=columns, rows=rows, dax=query)

    def list_tables(self) -> list[dict]:
        r = self._dmv("SELECT [Name] FROM $SYSTEM.TMSCHEMA_TABLES")
        return [{"name": row[0], "columns": [], "row_count": None}
                for row in r.rows]

    def get_table_schema(self, table_name: str) -> dict:
        r = self._dmv(
            "SELECT [ColumnName], [DataType] FROM $SYSTEM.TMSCHEMA_COLUMNS "
            f"WHERE [TableName] = '{table_name}'")
        return {"name": table_name,
                "columns": [{"name": row[0], "type": str(row[1])}
                            for row in r.rows], "row_count": None}

    def get_model_relationships(self) -> list[dict]:
        r = self._dmv(
            "SELECT [FromTable], [FromColumn], [ToTable], [ToColumn] "
            "FROM $SYSTEM.TMSCHEMA_RELATIONSHIPS")
        return [{"from_table": row[0], "from_column": row[1],
                 "to_table": row[2], "to_column": row[3],
                 "cardinality": "Many to One", "active": True}
                for row in r.rows]

    def list_measures(self) -> list[dict]:
        r = self._dmv(
            "SELECT [MeasureName], [Expression] FROM $SYSTEM.TMSCHEMA_MEASURES")
        return [{"name": row[0], "dax": row[1], "description": "",
                 "format": "currency"} for row in r.rows]

    def search_model_metadata(self, keyword: str) -> list[dict]:
        kw = (keyword or "").lower()
        hits = []
        for t in self.list_tables():
            if kw in t["name"].lower():
                hits.append({"kind": "table", "name": t["name"], "description": ""})
        for m in self.list_measures():
            if kw in m["name"].lower():
                hits.append({"kind": "measure", "name": m["name"],
                             "description": m["dax"]})
        return hits

    def execute_dax(self, dax: str, timeout_seconds: int = 30,
                    max_rows: int = 1000) -> QueryResult:
        validate_dax(dax, max_rows=max_rows)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(dax)
            columns = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchmany(max_rows + 1)]
        if len(rows) > max_rows:
            raise ConnectorError(
                f"Query returned more than {max_rows} rows (result size limit).")
        return QueryResult(columns=columns, rows=rows, dax=dax)


class DesktopConnector(XmlaConnector):
    """Power BI Desktop local Analysis Services instance (Windows only).

    Desktop must be running with a model open. The port is detected with
    detect_desktop_port(); the dataset name is the .pbix file name.
    """

    name = "desktop"

    def __init__(self, dataset: str, port: int | None = None):
        port = port or detect_desktop_port()
        if not port:
            raise NotSupportedError(
                "No Power BI Desktop Analysis Services instance found on "
                "localhost. Open a model in Power BI Desktop (Windows) and "
                "retry. See docs/POWERBI_SETUP.md.")
        super().__init__(endpoint=f"localhost:{port}", dataset=dataset)
