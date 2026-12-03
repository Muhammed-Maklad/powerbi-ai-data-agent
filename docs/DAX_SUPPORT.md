# Supported DAX Subset (Local Test Mode)

The local connector translates DAX to DuckDB SQL. Anything outside this
subset raises `UnsupportedDAXError` — the agent reports it honestly
instead of faking a result. The REST/XMLA connectors send DAX to the
real engine, so they support full DAX; the subset below only limits
the *offline test mode*.

## Statements

| Pattern | Supported |
|---|---|
| `EVALUATE ROW("Name", expr, ...)` | ✅ scalar, one row |
| `EVALUATE SUMMARIZECOLUMNS('T'[Col], ..., "Name", expr)` | ✅ grouped |
| `EVALUATE TOPN(n, SUMMARIZECOLUMNS(...), [Measure])` | ✅ ranking |
| `CALCULATETABLE`, `ADDCOLUMNS`, `SUMMARIZE` | ❌ not in local mode |

## Expressions

- Measures: `[Total Revenue]`, `[Total Cost]`, `[Total Profit]`,
  `[Profit Margin]`, `[Total Quantity]`, `[Order Count]`,
  `[Avg Order Value]` (registry in `dax/measures.py`)
- Aggregations: `SUM`, `SUMX`, `AVERAGE`, `AVERAGEX`, `MIN`, `MAX`,
  `COUNT`, `COUNTROWS`, `DISTINCTCOUNT`
- `CALCULATE(expr, filter, ...)` — filters: boolean comparisons
  (`YEAR('Date'[Date]) = 2026`, `'Products'[Category] = "Laptops"`),
  `FILTER('Table', cond)`, `ALL('Table')` (no-op locally)
- Time intelligence: `SAMEPERIODLASTYEAR('Date'[Date])` and
  `DATEADD('Date'[Date], -1, YEAR)` as `CALCULATE` filters alongside
  an explicit year filter; `YEAR()`
- `DIVIDE(a, b[, alt])`, `RELATED('Products'[Category])`,
  `IF(cond, a, b)`, arithmetic `+ - * /`, comparisons, `&&`, `||`
- `FILTER('Date', ...)` as a `SUMMARIZECOLUMNS` filter argument

## Limits of the local translator

- `CALCULATE` inside a grouped query applies its filters to the whole
  query (one filter context per query); in `ROW` each `CALCULATE` gets
  its own subquery, so YoY (two years side by side) works.
- No row-context iterators beyond `SUMX`/`AVERAGEX` over `Sales`.
- No variables (`VAR`/`RETURN`), no `SWITCH`/`SELECTEDVALUE` evaluation
  (accepted by the validator but not translated — raises
  `UnsupportedDAXError`).
- The local model has no RLS; RLS is a property of the live Power BI
  dataset and is respected by the REST/XMLA connectors.

## Examples (all verified by tests)

```dax
EVALUATE
ROW(
    "Total Revenue",
    CALCULATE([Total Revenue], YEAR('Date'[Date]) = 2026)
)
-- → 11,644,000

EVALUATE
SUMMARIZECOLUMNS('Products'[Category],
    FILTER('Date', YEAR('Date'[Date]) = 2026),
    "Total Revenue", [Total Revenue])
-- → 6 rows, total 11,644,000

EVALUATE
TOPN(5, SUMMARIZECOLUMNS('Products'[ProductName],
    "Total Revenue", [Total Revenue]), [Total Revenue])
-- → Desktop Workstation 6,688,000 (all-time top)
```
