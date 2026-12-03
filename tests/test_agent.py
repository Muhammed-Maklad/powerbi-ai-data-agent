"""End-to-end tests: the agent's numbers are checked against ground truth
computed INDEPENDENTLY from the CSV files (plain csv module, not the
agent's own code), so a wrong translator cannot pass by agreeing with
itself.
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from powerbi_ai_agent.agent.orchestrator import Orchestrator
from powerbi_ai_agent.agent.reasoning import compare_periods, growth_rate
from powerbi_ai_agent.connectors.local import LocalTabularConnector
from powerbi_ai_agent.dax.generator import generate_dax, parse_intent
from powerbi_ai_agent.dax.validator import UnsupportedDAXError, validate_dax
from powerbi_ai_agent.security import SecurityError

DATA = Path(__file__).resolve().parent.parent / "data" / "sample"


def ground_truth() -> dict:
    """Independent recomputation from the raw CSVs."""
    sales = list(csv.DictReader(open(DATA / "Sales.csv", encoding="utf-8")))
    products = {r["ProductID"]: r for r in
                csv.DictReader(open(DATA / "Products.csv", encoding="utf-8"))}
    by_year: dict[int, dict] = {}
    by_cat: dict[str, float] = {}
    by_prod: dict[str, float] = {}
    for r in sales:
        y = int(r["OrderDate"][:4])
        rev, cost, profit = float(r["Revenue"]), float(r["Cost"]), float(r["Profit"])
        d = by_year.setdefault(y, {"revenue": 0.0, "cost": 0.0, "profit": 0.0,
                                   "qty": 0, "orders": set()})
        d["revenue"] += rev
        d["cost"] += cost
        d["profit"] += profit
        d["qty"] += int(r["Quantity"])
        d["orders"].add(r["OrderID"])
        by_cat[products[r["ProductID"]]["Category"]] = \
            by_cat.get(products[r["ProductID"]]["Category"], 0.0) + rev
        by_prod[products[r["ProductID"]]["ProductName"]] = \
            by_prod.get(products[r["ProductID"]]["ProductName"], 0.0) + rev
    for d in by_year.values():
        d["orders"] = len(d["orders"])
    return {"by_year": by_year, "by_cat": by_cat, "by_prod": by_prod}


@pytest.fixture(scope="module")
def connector():
    return LocalTabularConnector(DATA)


@pytest.fixture()
def orch(connector):
    # Fresh orchestrator per test: follow-up context must not leak
    # between tests (a previous question's year/metric would otherwise
    # be inherited, which is correct behaviour for a conversation but
    # wrong for isolated assertions).
    return Orchestrator(connector)


@pytest.fixture(scope="module")
def gt():
    return ground_truth()


# --- metadata discovery -------------------------------------------------
def test_list_tables(connector):
    names = [t["name"] for t in connector.list_tables()]
    assert names == ["Sales", "Products", "Customers", "Date"]
    sales = connector.get_table_schema("Sales")
    assert {c["name"] for c in sales["columns"]} >= {
        "OrderID", "Revenue", "Cost", "Profit", "Quantity"}
    assert sales["row_count"] == 1580


def test_table_schema_types(connector):
    schema = connector.get_table_schema("Sales")
    types = {c["name"]: c["type"] for c in schema["columns"]}
    assert types["Revenue"] == "Currency"
    assert types["OrderDate"] == "Date"
    assert types["Quantity"] == "Integer"


def test_measures_discovery(connector):
    names = [m["name"] for m in connector.list_measures()]
    assert "Total Revenue" in names and "Total Profit" in names
    assert "Profit Margin" in names and "Avg Order Value" in names
    m = connector.get_measure_definition("Total Revenue")
    assert m["dax"] == "SUM('Sales'[Revenue])"


def test_relationships(connector):
    rels = connector.get_model_relationships()
    assert len(rels) == 3
    assert {(r["from_table"], r["to_table"]) for r in rels} == {
        ("Sales", "Products"), ("Sales", "Customers"), ("Sales", "Date")}


def test_search_metadata(connector):
    hits = connector.search_model_metadata("Revenue")
    assert any(h["name"] == "Total Revenue" for h in hits)
    assert any(h["name"] == "Sales[Revenue]" for h in hits)


# --- DAX generation (schema-grounded) -----------------------------------
def test_generate_dax_reuses_existing_measure():
    dax, intent = generate_dax("What was the total revenue in 2026?")
    assert "[Total Revenue]" in dax
    assert "YEAR('Date'[Date]) = 2026" in dax
    assert intent["metric"] == "Total Revenue"


def test_generate_dax_profit_and_grouping():
    dax, intent = generate_dax("Show profit by category in 2025")
    assert "[Total Profit]" in dax
    assert "'Products'[Category]" in dax
    assert intent["group_by"] == ("Products", "Category")


def test_generate_dax_topn():
    dax, intent = generate_dax("What are the top 3 products by revenue?")
    assert dax.startswith("EVALUATE\nTOPN(3,")
    assert intent["top_n"] == 3


# --- DAX execution: exact numerical correctness --------------------------
def test_revenue_2026_exact(orch, gt):
    ans = orch.ask("What was the total revenue in 2026?")
    assert ans.error is None
    assert ans.results["rows"][0][0] == pytest.approx(gt["by_year"][2026]["revenue"])
    assert "11,644,000" in ans.answer


@pytest.mark.parametrize("year", [2024, 2025, 2026])
def test_revenue_per_year_exact(orch, gt, year):
    ans = orch.ask(f"What was the total revenue in {year}?")
    assert ans.error is None
    assert ans.results["rows"][0][0] == pytest.approx(gt["by_year"][year]["revenue"])


def test_profit_and_cost_2026_exact(orch, gt):
    assert orch.ask("What is the total profit in 2026?").results["rows"][0][0] == \
        pytest.approx(gt["by_year"][2026]["profit"])
    assert orch.ask("What is the total cost in 2026?").results["rows"][0][0] == \
        pytest.approx(gt["by_year"][2026]["cost"])


def test_quantity_and_orders_exact(orch, gt):
    assert orch.ask("What is the total quantity sold in 2026?").results["rows"][0][0] == \
        pytest.approx(gt["by_year"][2026]["qty"])
    assert orch.ask("How many orders were there in 2026?").results["rows"][0][0] == \
        pytest.approx(gt["by_year"][2026]["orders"])


def test_revenue_by_category_exact(orch, gt):
    ans = orch.ask("Show revenue by category")
    assert ans.error is None
    got = dict((r[0], r[1]) for r in ans.results["rows"])
    for cat, val in gt["by_cat"].items():
        assert got[cat] == pytest.approx(val)
    assert sum(got.values()) == pytest.approx(
        sum(v["revenue"] for v in gt["by_year"].values()))


def test_top5_products_exact(orch, gt):
    ans = orch.ask("What are the top 5 products by revenue?")
    assert ans.error is None
    rows = ans.results["rows"]
    assert len(rows) == 5
    expected = sorted(gt["by_prod"].items(), key=lambda kv: -kv[1])[:5]
    assert rows[0][0] == expected[0][0]
    assert rows[0][1] == pytest.approx(expected[0][1])
    assert rows[0][1] >= rows[-1][1]  # ranked descending


def test_yoy_exact(orch, gt):
    ans = orch.ask("Compare total revenue 2026 vs 2025 (YoY)")
    assert ans.error is None
    cur, prev = ans.results["rows"][0]
    assert cur == pytest.approx(gt["by_year"][2026]["revenue"])
    assert prev == pytest.approx(gt["by_year"][2025]["revenue"])
    assert "+19.53%" in ans.answer


def test_compare_periods_tool(connector, gt):
    res = compare_periods(connector, "Total Revenue", "2026", "2025")
    assert res["value_a"] == pytest.approx(gt["by_year"][2026]["revenue"])
    assert res["growth_pct"] == pytest.approx(
        growth_rate(gt["by_year"][2026]["revenue"],
                    gt["by_year"][2025]["revenue"]))


def test_percent_of_total_sums_to_100(orch):
    ans = orch.ask("Show revenue by category in 2026")
    shares = ans.analysis.get("share_of_total", [])
    assert shares
    assert sum(s["share_pct"] for s in shares) == pytest.approx(100.0, abs=0.1)


# --- follow-up context ---------------------------------------------------
def test_follow_up_reuses_previous_metric_and_year(orch):
    orch.ask("What was the total revenue in 2026?")
    ans = orch.ask("And what about the profit?")
    assert ans.error is None
    assert ans.intent["metric"] == "Total Profit"
    assert ans.intent["year"] == 2026
    assert ans.results["rows"][0][0] == pytest.approx(2990320.0)


# --- Arabic ---------------------------------------------------------------
def test_arabic_question_same_number(orch, gt):
    en = orch.ask("What was the total revenue in 2026?")
    ar = orch.ask("ما هو إجمالي الإيرادات في 2026؟")
    assert ar.error is None
    assert ar.language == "ar"
    assert ar.results["rows"][0][0] == pytest.approx(gt["by_year"][2026]["revenue"])
    assert ar.results["rows"][0][0] == en.results["rows"][0][0]
    assert "11,644,000" in ar.answer


def test_arabic_profit(orch, gt):
    ans = orch.ask("ما هو إجمالي الربح في 2025؟")
    assert ans.error is None
    assert ans.results["rows"][0][0] == pytest.approx(gt["by_year"][2025]["profit"])


# --- invalid / missing / unsupported DAX ----------------------------------
def test_invalid_dax_rejected():
    with pytest.raises(SecurityError):
        validate_dax("DROP TABLE Sales")
    with pytest.raises(SecurityError):
        validate_dax("SELECT * FROM Sales")
    with pytest.raises(SecurityError):
        validate_dax("EVALUATE ROW(\"x\", 1); DELETE FROM Sales")


def test_unsupported_dax_raises_not_fakes(connector):
    with pytest.raises((UnsupportedDAXError, Exception)) as exc:
        connector.execute_dax("EVALUATE CALCULATETABLE('Sales')")
    assert "unsupported" in str(exc.value).lower()


def test_unknown_measure_rejected(connector):
    with pytest.raises(Exception):
        connector.execute_dax("EVALUATE ROW(\"x\", [Nonexistent Measure])")


def test_missing_data_empty_result(connector):
    # Year 2030 has no data: SUM over no rows is NULL, not a fake number.
    res = connector.execute_dax(
        "EVALUATE ROW(\"Total Revenue\", "
        "CALCULATE([Total Revenue], YEAR('Date'[Date]) = 2030))")
    assert res.rows[0][0] is None


def test_unbalanced_parens_rejected():
    with pytest.raises(SecurityError):
        validate_dax("EVALUATE ROW(\"x\", SUM('Sales'[Revenue])")


# --- glossary / RAG --------------------------------------------------------
def test_glossary_arabic_search():
    from powerbi_ai_agent.knowledge.rag import Glossary, build_default_rag
    g = Glossary()
    assert any(t["term"] == "Total Revenue" for t in g.search("الإيرادات"))
    rag = build_default_rag()
    hits = rag.retrieve("what is profit margin")
    assert hits and "Profit Margin" in hits[0]["text"]
