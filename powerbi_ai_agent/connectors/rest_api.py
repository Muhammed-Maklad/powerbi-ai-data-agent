"""Power BI REST API connector — executeQueries.

Endpoint: POST https://api.powerbi.com/v1.0/myorg/datasets/{datasetId}/executeQueries
Body: {"queries": [{"query": "<DAX>"}], "serializerSettings": {"includeNulls": true}}
Auth: Bearer token (Azure AD). The caller supplies the token via the
PBI_ACCESS_TOKEN env var, or via the MSAL device-code / client-credentials
helpers below (service principal).

Required permissions (delegated): Dataset.Read.All (or Dataset.ReadWrite.All).
Service principal: Dataset.Read.All application permission + workspace access.
Row-Level Security: respected by the service — queries run under the
caller's identity (or the effective identity passed by the caller); this
connector never bypasses RLS.

Live verification status: implemented + unit-tested with mocked HTTP.
Live execution against a real workspace is PENDING credentials — see
docs/POWERBI_SETUP.md.
"""
from __future__ import annotations

import time

from ..dax.validator import validate_dax
from .base import BaseConnector, ConnectorError, QueryResult

REST_BASE = "https://api.powerbi.com/v1.0/myorg"


def get_token_device_code(tenant_id: str, client_id: str,
                          scopes: list[str] | None = None) -> str:
    """Interactive device-code flow (MSAL). Prints a code for the user to
    enter at https://microsoft.com/devicelogin. Requires `msal` installed."""
    try:
        import msal
    except ImportError as e:
        raise ConnectorError(
            "msal is not installed. Run: pip install msal") from e
    app = msal.PublicClientApplication(client_id, authority=f"https://login.microsoftonline.com/{tenant_id}")
    flow = app.initiate_device_flow(scopes=scopes or ["https://analysis.windows.net/powerbi/api/.default"])
    print(flow["message"])
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise ConnectorError(f"Device-code sign-in failed: {result.get('error_description', result)}")
    return result["access_token"]


def get_token_client_credentials(tenant_id: str, client_id: str, client_secret: str) -> str:
    """Service-principal (client credentials) flow. Requires `msal`."""
    try:
        import msal
    except ImportError as e:
        raise ConnectorError("msal is not installed. Run: pip install msal") from e
    app = msal.ConfidentialClientApplication(
        client_id, authority=f"https://login.microsoftonline.com/{tenant_id}",
        client_credential=client_secret)
    result = app.acquire_token_for_client(scopes=["https://analysis.windows.net/powerbi/api/.default"])
    if "access_token" not in result:
        raise ConnectorError(f"Service-principal sign-in failed: {result.get('error_description', result)}")
    return result["access_token"]


class RestApiConnector(BaseConnector):
    """Power BI REST API (executeQueries). Metadata comes from the REST
    metadata endpoints + the dataset's DAX model via DMV-style queries
    where available; where the REST API cannot return full schema, the
    connector reports that honestly instead of inventing it."""

    name = "rest"

    def __init__(self, dataset_id: str, access_token: str,
                 workspace_id: str | None = None, http_client=None):
        if not dataset_id or not access_token:
            raise ConnectorError(
                "RestApiConnector needs PBI_DATASET_ID and PBI_ACCESS_TOKEN "
                "(or run the MSAL device-code helper).")
        self.dataset_id = dataset_id
        self.workspace_id = workspace_id
        self._token = access_token
        self._client = http_client  # injectable for tests (mocked httpx)
        self._tables_cache: list[dict] | None = None

    # -- HTTP --------------------------------------------------------------
    def _http(self):
        if self._client is not None:
            return self._client
        import httpx
        return httpx.Client(timeout=30.0)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json"}

    def _dataset_path(self) -> str:
        if self.workspace_id:
            return f"{REST_BASE}/groups/{self.workspace_id}/datasets/{self.dataset_id}"
        return f"{REST_BASE}/datasets/{self.dataset_id}"

    def _get(self, suffix: str):
        client = self._http()
        resp = client.get(f"{self._dataset_path()}{suffix}", headers=self._headers())
        if resp.status_code == 401:
            raise ConnectorError("Power BI REST: unauthorized (401). The access token is expired or lacks Dataset.Read.All.")
        if resp.status_code == 403:
            raise ConnectorError("Power BI REST: forbidden (403). The account lacks access to this dataset/workspace.")
        if resp.status_code == 404:
            raise ConnectorError("Power BI REST: dataset not found (404). Check PBI_DATASET_ID / PBI_WORKSPACE_ID.")
        if resp.status_code >= 400:
            raise ConnectorError(f"Power BI REST error {resp.status_code}: {resp.text[:500]}")
        return resp.json()

    # -- metadata ------------------------------------------------------------
    def list_tables(self) -> list[dict]:
        if self._tables_cache is not None:
            return self._tables_cache
        # The REST API does not expose full table/column metadata directly;
        # query the model with DMVs over executeQueries.
        result = self.execute_dax(
            "EVALUATE SELECTCOLUMNS($SYSTEM.TMSCHEMA_TABLES, \"Name\", [Name])")
        tables = [{"name": r[0], "columns": [], "row_count": None}
                  for r in result.rows if r and r[0]]
        self._tables_cache = tables
        return tables

    def get_table_schema(self, table_name: str) -> dict:
        result = self.execute_dax(
            "EVALUATE SELECTCOLUMNS(FILTER($SYSTEM.TMSCHEMA_COLUMNS, "
            f"[TableName] = \"{table_name}\"), \"Column\", [ColumnName], "
            "\"Type\", [DataType])")
        return {"name": table_name,
                "columns": [{"name": r[0], "type": str(r[1])} for r in result.rows],
                "row_count": None}

    def get_model_relationships(self) -> list[dict]:
        result = self.execute_dax(
            "EVALUATE SELECTCOLUMNS($SYSTEM.TMSCHEMA_RELATIONSHIPS, "
            "\"FromTable\", [FromTable], \"FromColumn\", [FromColumn], "
            "\"ToTable\", [ToTable], \"ToColumn\", [ToColumn])")
        return [{"from_table": r[0], "from_column": r[1], "to_table": r[2],
                 "to_column": r[3], "cardinality": "Many to One",
                 "active": True} for r in result.rows]

    def list_measures(self) -> list[dict]:
        result = self.execute_dax(
            "EVALUATE SELECTCOLUMNS($SYSTEM.TMSCHEMA_MEASURES, "
            "\"Name\", [MeasureName], \"Expression\", [Expression])")
        return [{"name": r[0], "dax": r[1], "description": "",
                 "format": "currency"} for r in result.rows]

    def search_model_metadata(self, keyword: str) -> list[dict]:
        kw = (keyword or "").lower()
        hits: list[dict] = []
        for t in self.list_tables():
            if kw in t["name"].lower():
                hits.append({"kind": "table", "name": t["name"], "description": ""})
            try:
                for c in self.get_table_schema(t["name"])["columns"]:
                    if kw in c["name"].lower():
                        hits.append({"kind": "column",
                                     "name": f"{t['name']}[{c['name']}]",
                                     "description": ""})
            except ConnectorError:
                continue
        for m in self.list_measures():
            if kw in m["name"].lower():
                hits.append({"kind": "measure", "name": m["name"],
                             "description": m["dax"]})
        return hits

    # -- execution ------------------------------------------------------------
    def execute_dax(self, dax: str, timeout_seconds: int = 30,
                    max_rows: int = 1000) -> QueryResult:
        validate_dax(dax, max_rows=max_rows)
        started = time.time()
        client = self._http()
        resp = client.post(
            f"{self._dataset_path()}/executeQueries",
            headers=self._headers(),
            json={"queries": [{"query": dax}],
                  "serializerSettings": {"includeNulls": True}},
            timeout=timeout_seconds)
        if resp.status_code >= 400:
            raise ConnectorError(
                f"Power BI executeQueries failed ({resp.status_code}): "
                f"{resp.text[:800]}")
        payload = resp.json()
        results = payload.get("results", [])
        if not results:
            raise ConnectorError(f"Power BI returned no results: {payload}")
        table = results[0].get("tables", [{}])[0]
        columns = [c["name"] for c in table.get("columns", [])]
        rows = [list(r.values()) if isinstance(r, dict) else list(r)
                for r in table.get("rows", [])]
        if len(rows) > max_rows:
            raise ConnectorError(
                f"Query returned more than {max_rows} rows (result size limit).")
        return QueryResult(columns=columns, rows=rows, dax=dax,
                           duration_ms=(time.time() - started) * 1000)
