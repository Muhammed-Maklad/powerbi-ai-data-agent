# Test Results

Run: `pytest tests/ -q` (Python 3.12, venv with `pip install -r requirements.txt`)

## Final run (2026-12-03)

```
43 passed, 1 warning in 1.23s
```

(The single warning is a Starlette deprecation notice about `httpx`
in `TestClient`, not a test failure.)

## Coverage by area

| Area | Tests | Result |
|---|---|---|
| Metadata discovery (tables, columns/types, measures, relationships, search) | 5 | ✅ pass |
| DAX generation grounded in schema (measure reuse, grouping, Top-N) | 3 | ✅ pass |
| DAX execution — exact numbers vs ground truth recomputed independently from the CSVs (revenue 2024/2025/2026, profit, cost, quantity, orders, by-category, Top-5, YoY) | 9 | ✅ pass |
| compare_periods tool + % of total sums to 100 | 2 | ✅ pass |
| Follow-up context (metric/year reuse) | 1 | ✅ pass |
| Arabic questions (same executed number as English) | 2 | ✅ pass |
| Invalid / destructive / unsupported DAX handling, empty result (year 2030 → NULL, not a fake number) | 5 | ✅ pass |
| Glossary / RAG retrieval | 1 | ✅ pass |
| REST connector with mocked HTTP (no live calls) | 5 | ✅ pass |
| FastAPI smoke tests (health, chat EN/AR, model endpoints, DAX execute/explain, usage) | 8 | ✅ pass |
| Security (read-only guard, prompt-injection sanitiser) | 2 | ✅ pass |

## Verified ground-truth numbers (sample data, seed 42)

- Total Revenue: 2024 = 7,823,950 · 2025 = 9,741,850 · 2026 = **11,644,000** EGP; all-time 29,209,800 EGP
- Total Profit 2026 = 2,990,320 EGP; Total Cost 2026 = 8,653,680 EGP
- Orders 2026 = 640; Quantity 2026 = 1,463
- YoY revenue 2026 vs 2025 = **+19.53%**
- Top product (all time): Desktop Workstation 6,688,000 EGP
- Top category 2026: Laptops 4,193,000 EGP

## Other verification

- `python -m py_compile` over all source files: OK
- Streamlit headless smoke test: `streamlit run app/streamlit_app.py`
  served HTTP 200 on `/healthz` and returned the app HTML
- FastAPI smoke: covered by `tests/test_api_security.py` via TestClient
- Secrets grep (`api key` / `password` / `token` assignments): no secrets
  found (the string `test-token` appears only in mocked-HTTP tests)

## Not live-tested (honest status)

- REST `executeQueries` against a real Power BI workspace: implemented +
  mocked tests only — needs `PBI_DATASET_ID` + a valid Azure AD token.
- XMLA endpoint: implemented; needs a Premium/Fabric capacity + `pyadomd`.
- Power BI Desktop local model: implemented (port detection); needs
  Windows + Desktop running with a model open.
