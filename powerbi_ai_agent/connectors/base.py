"""Connector abstraction — every Power BI connection method implements
the same interface, so the agent, tools and UI never care which one is
in use. All connectors are READ-ONLY by construction: the only query
method is execute_dax(), which runs a single validated EVALUATE query.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    dax: str = ""
    duration_ms: float = 0.0
    row_count: int = 0

    def __post_init__(self):
        self.row_count = len(self.rows)

    def as_dicts(self) -> list[dict]:
        return [dict(zip(self.columns, r)) for r in self.rows]

    def scalar(self):
        if not self.rows or not self.rows[0]:
            return None
        return self.rows[0][0]


class ConnectorError(Exception):
    """Connection / execution failure against a real model."""


class NotSupportedError(ConnectorError):
    """The requested method cannot run here (missing driver, licence,
    platform). Carries what the user needs to fix it."""


class BaseConnector(ABC):
    """Same metadata + execution API for local, REST, XMLA and Desktop."""

    name: str = "base"

    @abstractmethod
    def list_tables(self) -> list[dict]:
        """[{"name": "Sales", "columns": [...], "row_count": n}, ...]"""

    @abstractmethod
    def get_table_schema(self, table_name: str) -> dict:
        """{"name", "columns": [{"name","type","description"}], "row_count"}"""

    @abstractmethod
    def get_model_relationships(self) -> list[dict]:
        """[{"from_table","from_column","to_table","to_column","cardinality"}]"""

    @abstractmethod
    def list_measures(self) -> list[dict]:
        """[{"name","dax","description","format"}]"""

    def get_measure_definition(self, measure_name: str) -> dict:
        for m in self.list_measures():
            if m["name"].lower() == measure_name.lower():
                return m
        raise ConnectorError(f"Measure not found: {measure_name}")

    @abstractmethod
    def search_model_metadata(self, keyword: str) -> list[dict]:
        """Tables / columns / measures whose name or description matches."""

    @abstractmethod
    def execute_dax(self, dax: str, timeout_seconds: int = 30,
                    max_rows: int = 1000) -> QueryResult:
        """Execute ONE validated read-only DAX query and return rows."""

    def model_summary(self) -> dict:
        return {
            "connector": self.name,
            "tables": [t["name"] for t in self.list_tables()],
            "measures": [m["name"] for m in self.list_measures()],
            "relationships": len(self.get_model_relationships()),
        }
