"""REST connector unit tests with mocked HTTP — no live Power BI calls."""
from __future__ import annotations

import json

import pytest

from powerbi_ai_agent.connectors.rest_api import RestApiConnector


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeClient:
    """Records requests; returns canned executeQueries responses."""

    def __init__(self):
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"method": "POST", "url": url, "json": json})
        dax = json["queries"][0]["query"]
        assert "Bearer test-token" in headers["Authorization"]
        assert dax.strip().upper().startswith("EVALUATE")
        return FakeResponse(200, {
            "results": [{
                "tables": [{
                    "columns": [{"name": "Total Revenue"}],
                    "rows": [{"Total Revenue": 11644000}],
                }],
            }],
        })

    def get(self, url, headers=None):
        self.calls.append({"method": "GET", "url": url})
        return FakeResponse(200, {"value": []})


@pytest.fixture
def conn():
    return RestApiConnector(dataset_id="ds-123", access_token="test-token",
                            http_client=FakeClient())


def test_execute_dax_posts_to_execute_queries(conn):
    res = conn.execute_dax(
        "EVALUATE ROW(\"Total Revenue\", [Total Revenue])")
    assert res.columns == ["Total Revenue"]
    assert res.rows == [[11644000]]
    call = conn._client.calls[0]
    assert call["url"].endswith("/datasets/ds-123/executeQueries")
    assert "includeNulls" in str(call["json"])


def test_execute_dax_validates_before_http(conn):
    with pytest.raises(Exception):
        conn.execute_dax("DROP TABLE Sales")
    assert conn._client.calls == []  # nothing was sent


def test_execute_dax_http_error(conn):
    class BadClient(FakeClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return FakeResponse(403, text="Forbidden")
    bad = RestApiConnector(dataset_id="ds-123", access_token="t",
                           http_client=BadClient())
    with pytest.raises(Exception, match="403"):
        bad.execute_dax("EVALUATE ROW(\"x\", [Total Revenue])")


def test_workspace_scoped_path():
    c = RestApiConnector(dataset_id="ds-1", access_token="t",
                         workspace_id="ws-9", http_client=FakeClient())
    assert "/groups/ws-9/datasets/ds-1" in c._dataset_path()


def test_missing_credentials_rejected():
    with pytest.raises(Exception):
        RestApiConnector(dataset_id="", access_token="")
