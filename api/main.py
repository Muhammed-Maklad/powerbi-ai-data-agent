"""FastAPI backend for the Power BI AI Data Analyst Agent.

Endpoints:
  GET  /health
  POST /api/chat            {"question": str} -> answer + DAX + results
  GET  /api/model/tables
  GET  /api/model/measures
  GET  /api/model/relationships
  POST /api/dax/execute    {"dax": str} -> validated execution result
  POST /api/dax/explain    {"dax": str}
  GET  /api/usage           token + DAX usage summary

Run:  uvicorn api.main:app --reload
Default mode is LOCAL (sample data) — no Power BI credentials needed.
Set PBI_MODE=rest + PBI_DATASET_ID + PBI_ACCESS_TOKEN for a live model.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from powerbi_ai_agent.agent.orchestrator import Orchestrator
from powerbi_ai_agent.agent.reasoning import explain_dax
from powerbi_ai_agent.config import settings
from powerbi_ai_agent.connectors.local import LocalTabularConnector
from powerbi_ai_agent.connectors.rest_api import RestApiConnector
from powerbi_ai_agent.connectors.xmla import DesktopConnector, XmlaConnector
from powerbi_ai_agent.dax.validator import validate_dax
from powerbi_ai_agent.llm.providers import build_llm
from powerbi_ai_agent.security import SecurityError


def build_connector():
    mode = settings.pbi_mode.lower()
    if mode == "local":
        return LocalTabularConnector(settings.sample_data_dir)
    if mode == "rest":
        return RestApiConnector(dataset_id=settings.pbi_dataset_id,
                                access_token=settings.pbi_access_token,
                                workspace_id=settings.pbi_workspace_id or None)
    if mode == "xmla":
        return XmlaConnector(endpoint=settings.pbi_xmla_endpoint,
                             dataset=settings.pbi_dataset_id,
                             access_token=settings.pbi_access_token)
    if mode == "desktop":
        return DesktopConnector(dataset=settings.pbi_dataset_id,
                                port=settings.pbi_desktop_port or None)
    raise ValueError(f"Unknown PBI_MODE: {mode!r} (local | rest | xmla | desktop)")


app = FastAPI(title="Power BI AI Data Analyst Agent", version="0.1.0")
_connector = None
_orchestrator = None


def get_orchestrator() -> Orchestrator:
    global _connector, _orchestrator
    if _orchestrator is None:
        _connector = build_connector()
        _orchestrator = Orchestrator(_connector, llm=build_llm(settings),
                                     settings=settings)
    return _orchestrator


class ChatRequest(BaseModel):
    question: str


class DaxRequest(BaseModel):
    dax: str


@app.get("/health")
def health():
    return {"status": "ok", "mode": settings.pbi_mode,
            "llm_provider": settings.llm_provider,
            "config": settings.redacted()}


@app.post("/api/chat")
def chat(req: ChatRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question is empty.")
    orch = get_orchestrator()
    ans = orch.ask(req.question)
    if ans.error:
        raise HTTPException(status_code=400, detail=ans.error)
    return {"question": ans.question, "answer": ans.answer,
            "language": ans.language, "dax": ans.dax,
            "results": ans.results, "intent": ans.intent,
            "analysis": ans.analysis, "steps": ans.steps,
            "usage": ans.usage}


@app.get("/api/model/tables")
def model_tables():
    return get_orchestrator().connector.list_tables()


@app.get("/api/model/measures")
def model_measures():
    return get_orchestrator().connector.list_measures()


@app.get("/api/model/relationships")
def model_relationships():
    return get_orchestrator().connector.get_model_relationships()


@app.post("/api/dax/execute")
def dax_execute(req: DaxRequest):
    orch = get_orchestrator()
    try:
        validate_dax(req.dax)
        result = orch.connector.execute_dax(
            req.dax, timeout_seconds=settings.dax_timeout_seconds,
            max_rows=settings.dax_max_rows)
    except (SecurityError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"columns": result.columns, "rows": result.rows,
            "row_count": result.row_count, "dax": req.dax,
            "duration_ms": round(result.duration_ms, 1)}


@app.post("/api/dax/explain")
def dax_explain(req: DaxRequest):
    return explain_dax(req.dax)


@app.get("/api/usage")
def usage():
    return get_orchestrator().usage.summary()
