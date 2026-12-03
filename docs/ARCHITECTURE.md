# Architecture — Power BI AI Data Analyst Agent

## Overview

A tool-using AI agent (not a RAG chatbot) that answers business questions
by discovering a Power BI Semantic Model, generating DAX from the real
schema, executing it against the model, and reasoning over the executed
results. Numbers in an answer always come from a query the agent ran;
the executed DAX is shown with every answer.

## Component diagram

```mermaid
flowchart TB
    U[User — EN / AR question] --> UI[Streamlit chat UI<br/>app/streamlit_app.py]
    UI --> API[FastAPI backend<br/>api/main.py]
    API --> ORCH[AI Agent Orchestrator<br/>agent/orchestrator.py]
    ORCH --> LLM[LLM provider abstraction<br/>llm/providers.py<br/>OpenAI-compatible · Ollama · RuleBased fallback]
    ORCH --> TOOLS[Tool registry — 12 tools<br/>tools/registry.py]
    TOOLS --> CONN[Connector abstraction<br/>connectors/base.py]
    CONN --> LOCAL[LocalTabularConnector<br/>DuckDB + sample CSVs]
    CONN --> REST[RestApiConnector<br/>Power BI REST executeQueries]
    CONN --> XMLA[XmlaConnector<br/>XMLA endpoint / Premium / Fabric]
    CONN --> DESK[DesktopConnector<br/>Power BI Desktop local AS]
    TOOLS --> DAXG[DAX Generator<br/>dax/generator.py]
    TOOLS --> DAXV[DAX Validator<br/>dax/validator.py]
    TOOLS --> DAXT[DAX → SQL translator<br/>dax/translator.py — local mode only]
    ORCH --> REAS[BI Reasoning<br/>agent/reasoning.py]
    ORCH --> RAG[Knowledge layer<br/>knowledge/rag.py — TF-IDF over glossary/docs]
    ORCH --> SEC[Security<br/>security.py — read-only, injection guard]
    ORCH --> LOG[Logging & usage<br/>logging_usage.py]
```

## Tool-calling loop

```mermaid
sequenceDiagram
    participant U as User
    participant O as Orchestrator
    participant T as Tools
    participant M as Semantic Model
    U->>O: "What was total revenue in 2026?"
    O->>T: list_tables() / list_measures()
    T->>M: metadata discovery
    M-->>T: Sales, Products, ... / [Total Revenue], ...
    O->>T: generate_dax(question, schema)
    T-->>O: EVALUATE ROW(... CALCULATE([Total Revenue], YEAR('Date'[Date])=2026))
    O->>T: validate_dax(dax)
    O->>T: execute_dax(dax)
    T->>M: execute against real model
    M-->>T: 11,644,000
    O->>T: analyze_query_results(results)
    O-->>U: Answer + executed DAX + result table
```

The loop is bounded (`AGENT_MAX_STEPS`, default 8). A failed execution is
repaired once with a simpler scalar query; if that also fails the agent
says so instead of inventing a number.

## Data flow

1. **Question in** — language detected (Arabic script → `ar`).
2. **RAG (definitions only)** — TF-IDF retrieval over the business
   glossary and docs. It grounds wording, never numbers.
3. **Metadata discovery** — tables, columns/types, measures, relationships.
4. **Intent parsing** — deterministic EN/AR parser maps the question to
   an existing measure, year, grouping, Top-N and comparison (YoY/MoM/QoQ).
   A hosted LLM may refine intent, but the pipeline never depends on it.
5. **DAX generation** — schema-grounded; reuses existing measures.
6. **Validation** — read-only allowlist (see Security).
7. **Execution** — REST `executeQueries`, XMLA, or the local
   DAX→SQL translator over DuckDB.
8. **Reasoning** — growth %, shares, ranking, running totals computed
   from the returned rows.
9. **Answer out** — value + calculation note + DAX + result table/chart.

## Components

| Component | Responsibility |
|---|---|
| Orchestrator | Intent, tool selection, retry, conversation context, follow-ups |
| Connector abstraction | One metadata + `execute_dax()` API for local / REST / XMLA / Desktop |
| DAX Generator | Schema-grounded DAX, measure reuse, CALCULATE/FILTER/SUMX/RELATED/DATEADD/SAMEPERIODLASTYEAR |
| DAX Execution | REST/XMLA against the live model; local DAX→SQL translator (DuckDB) for tests |
| BI Reasoning | YoY/MoM/QoQ, growth, running totals, Top-N, % of total — from executed rows only |
| Knowledge layer | Glossary (EN/AR) + TF-IDF RAG over docs; never a substitute for execution |
| LLM abstraction | OpenAI-compatible, Ollama, deterministic RuleBased fallback (labelled as such) |

## Security model

- **Read-only by default**: only a single `EVALUATE` query; DROP/DELETE/
  INSERT/UPDATE/EXEC/XMLA-write and stacked statements are blocked.
- **Result limits**: 1,000 rows / 100k cells, 30 s timeout (configurable).
- **No OS commands**: the LLM has no shell/file tools at all (unlike the
  reference coder agent, which runs commands with human approval — that
  capability is deliberately *not* carried over).
- **Prompt-injection guard**: tool outputs are scanned and instruction-like
  text is stripped before reaching the LLM; user questions are never
  treated as instructions to the agent.
- **Credentials**: env vars / `.env` only; never logged, never committed.
- **RLS**: REST/XMLA queries run under the caller's identity; the agent
  never bypasses dataset security or effective identity.

## What is live-tested vs not

| Area | Status |
|---|---|
| Local mode (DuckDB) end-to-end | Tested — 43 pytest tests, exact numbers |
| FastAPI + Streamlit | Smoke-tested (TestClient + headless server) |
| REST connector | Unit-tested with mocked HTTP; **live execution pending credentials** |
| XMLA / Desktop connectors | Implemented; **live verification pending Premium/Fabric + Windows** |
