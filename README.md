# Power BI AI Data Analyst Agent 📊

A genuine **tool-using AI Data Analyst Agent** for Power BI Semantic
Models — not a RAG chatbot, not a mocked demo.

Ask a question in English or Arabic. The agent discovers your model's
tables, columns, measures and relationships, generates DAX from the
**real schema**, executes it against the **real model**, inspects the
results, and answers with the executed DAX shown. It never invents
numbers: if a query returns nothing, it says so.

```
You:  What was the total revenue in 2026?
Agent: Total Revenue in 2026: 11,644,000 EGP

       Calculation: executed against the connected Power BI Semantic Model.
       DAX executed:
       EVALUATE
       ROW(
           "Total Revenue",
           CALCULATE([Total Revenue], YEAR('Date'[Date]) = 2026)
       )
```

## Features

- **12 real tools**: `list_tables`, `get_table_schema`,
  `get_model_relationships`, `list_measures`, `get_measure_definition`,
  `search_model_metadata`, `generate_dax`, `validate_dax`, `execute_dax`,
  `analyze_query_results`, `compare_periods`, `explain_calculation`
- **Multi-step agent loop** with metadata discovery, DAX validation,
  one repair retry, and conversation context for follow-ups
- **DAX engine**: schema-grounded generation reusing existing measures;
  `CALCULATE`, `FILTER`, `SUMX`, `RELATED`, `DATEADD`,
  `SAMEPERIODLASTYEAR`, `TOPN`, `SUMMARIZECOLUMNS`
- **Analytics**: totals, averages, YoY / MoM / QoQ, running totals,
  Top-N ranking, % of total, segmentation, time intelligence
- **Bilingual**: English + Arabic questions and answers
- **Knowledge layer**: EN/AR business glossary + lightweight TF-IDF RAG
  for definitions — never a substitute for executed queries
- **Security**: read-only DAX allowlist, result-size + timeout limits,
  prompt-injection guard, env-only credentials, RLS respected
- **LLM abstraction**: Google Gemini, OpenAI-compatible, Ollama (local),
  or a labelled deterministic RuleBased fallback for offline/test mode
- **UI**: Streamlit chat (history, DAX viewer, result tables + charts,
  model settings) + FastAPI backend

## Quickstart (local mode — no credentials needed)

```bash
git clone https://github.com/<you>/powerbi-ai-data-agent.git
cd powerbi-ai-data-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Chat UI
streamlit run app/streamlit_app.py

# or API only
uvicorn api.main:app --reload   # http://localhost:8000/health
```

Local mode loads the built-in sample dataset (1,580 orders, 2024–2026,
12 products, 40 customers) into DuckDB and executes DAX for real via a
DAX→SQL translator. See `docs/DAX_SUPPORT.md` for the supported subset.

## Connecting a live Power BI model

Copy `.env.example` to `.env` and set `PBI_MODE`:

| Mode | Needs | Docs |
|---|---|---|
| `local` (default) | nothing | — |
| `rest` | dataset ID + Azure AD token (`Dataset.Read.All`) | `docs/POWERBI_SETUP.md` |
| `xmla` | Premium/Fabric capacity + XMLA enabled + `pyadomd` | `docs/POWERBI_SETUP.md` |
| `desktop` | Power BI Desktop running (Windows) | `docs/POWERBI_SETUP.md` |

Live REST/XMLA execution is implemented and unit-tested with mocks;
live verification against a real workspace is pending credentials —
see `docs/POWERBI_SETUP.md` and `TEST_RESULTS.md`.

## Example questions (verified against the sample data)

| Question | Answer (executed) |
|---|---|
| What was the total revenue in 2026? | **11,644,000 EGP** |
| What was the total revenue in 2025? | 9,741,850 EGP |
| What was the total revenue in 2024? | 7,823,950 EGP |
| What is the total profit in 2026? | 2,990,320 EGP |
| Compare total revenue 2026 vs 2025 (YoY) | +19.53% |
| Show revenue by category in 2026 | Laptops 4,193,000 · Desktops 3,729,000 · Networking 1,625,400 · Monitors 1,258,000 · Accessories 497,600 · Storage 341,000 |
| Top 5 products by revenue (all time) | Desktop Workstation 6,688,000 · Laptop Pro 14 5,975,500 · Laptop Air 13 4,365,700 … |
| ما هو إجمالي الإيرادات في 2026؟ | 11,644,000 EGP (same executed number) |

More in `examples/example_questions.md`.

## Project structure

```
powerbi_ai_agent/
  agent/        orchestrator (tool loop, follow-ups) + reasoning
  connectors/   base abstraction; local (DuckDB) / rest / xmla / desktop
  dax/          generator, validator, DAX→SQL translator, measure registry
  llm/          OpenAI-compatible, Ollama, RuleBased fallback
  tools/        the 12 agent tools
  knowledge/    EN/AR glossary + TF-IDF RAG
  security.py   read-only guard, prompt-injection guard
  logging_usage.py  execution logs + token usage
api/            FastAPI backend
app/            Streamlit chat UI
data/sample/    sample CSVs + generator (deterministic, seed 42)
tests/          pytest — exact-number assertions vs independent ground truth
docs/           ARCHITECTURE.md, REFERENCE_RESEARCH.md, DAX_SUPPORT.md, POWERBI_SETUP.md
```

## Tests

```bash
pytest tests/ -q
# 43 passed
```

Tests recompute ground truth independently from the CSVs and assert
exact values (revenue/profit per year, YoY, Top-N, % of total),
plus Arabic parity, invalid/unsupported/destructive DAX handling,
REST mocks and FastAPI smoke tests. See `TEST_RESULTS.md`.

## Architecture

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (with Mermaid diagrams)
and [`docs/REFERENCE_RESEARCH.md`](docs/REFERENCE_RESEARCH.md) for how the
`stakpak/genai-agent-hackathon-cairo-2025` workshops informed this design
(multi-pass LLM, RAG grounding, tool-calling loops) and what was done
differently (read-only execution, no shell tools, verified numbers).

## Screenshots

> Screenshots are pending: the build environment had no headless browser
> to capture the Streamlit UI. Run `streamlit run app/streamlit_app.py`
> and capture the chat view, the DAX expander and the result charts to
> fill `screenshots/`.

## Known limitations

- Local mode supports the DAX subset in `docs/DAX_SUPPORT.md` (no `VAR`,
  no `CALCULATETABLE`, grouped `CALCULATE` shares one filter context).
- REST/XMLA live execution not yet verified against a real workspace.
- The RuleBased LLM composes answers deterministically; for fluent
  free-form narration configure an OpenAI-compatible provider or Ollama.

## License

MIT — see `LICENSE`.
