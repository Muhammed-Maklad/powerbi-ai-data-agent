"""AI Agent Orchestrator — the tool-using loop.

Flow per question (max ``agent_max_steps`` tool steps):
  1. understand intent (EN/AR) + retrieve glossary context (RAG)
  2. discover model metadata (list_tables, list_measures)
  3. generate DAX grounded in that schema
  4. validate DAX (read-only, supported functions)
  5. execute DAX against the real model (retry once with a repaired,
     simpler query if execution fails)
  6. analyse the executed results (growth, shares, ranking)
  7. compose the answer from the executed values only

The LLM is used for answer composition / intent refinement when a
hosted provider is configured. With the default rule-based provider the
answer is composed deterministically from the executed results.
Numbers NEVER come from the LLM — only from step 5.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..dax.generator import detect_language, generate_dax, parse_intent
from ..dax.measures import MEASURES
from ..dax.validator import UnsupportedDAXError
from ..knowledge.rag import build_default_rag
from ..llm.providers import BaseLLM, RuleBasedLLM
from ..logging_usage import ExecutionLog, UsageTracker
from ..security import SecurityError, contains_injection
from ..tools import registry as tools
from .reasoning import analyze_results, growth_rate


@dataclass
class AgentAnswer:
    question: str
    answer: str
    language: str = "en"
    dax: str | None = None
    results: dict | None = None
    intent: dict | None = None
    analysis: dict | None = None
    steps: list[dict] = field(default_factory=list)
    error: str | None = None
    usage: dict | None = None
    injection_flagged: bool = False


def _fmt(value, fmt: str = "currency") -> str:
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if fmt == "percent":
        return f"{v * 100:.2f}%"
    if fmt == "integer":
        return f"{v:,.0f}"
    if abs(v) >= 1:
        return f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{v:,.0f}"
    return f"{v:.4f}"


class Orchestrator:
    def __init__(self, connector, llm: BaseLLM | None = None,
                 settings=None, usage: UsageTracker | None = None):
        self.connector = connector
        self.llm = llm or RuleBasedLLM()
        self.settings = settings
        self.usage = usage or UsageTracker()
        self.log = ExecutionLog()
        self.history: list[dict] = []          # conversation context
        self.prev_context: dict = {}           # metric/year/group for follow-ups
        self.rag = build_default_rag()
        tools.bind_connector(connector)

    # -- public API -------------------------------------------------------
    def ask(self, question: str) -> AgentAnswer:
        started = time.time()
        lang = detect_language(question)
        flagged = contains_injection(question)
        steps: list[dict] = []
        try:
            answer = self._run(question, lang, steps)
        except (SecurityError, UnsupportedDAXError) as e:
            answer = AgentAnswer(question=question, answer="", language=lang,
                                 error=str(e), steps=steps,
                                 injection_flagged=flagged)
        except Exception as e:  # connector errors etc. — report honestly
            answer = AgentAnswer(question=question, answer="", language=lang,
                                 error=f"{type(e).__name__}: {e}", steps=steps,
                                 injection_flagged=flagged)
        answer.usage = self.usage.summary()
        answer.steps = steps
        self.history.append({"question": question,
                             "answer": answer.answer,
                             "dax": answer.dax, "error": answer.error})
        return answer

    # -- the loop ----------------------------------------------------------
    def _run(self, question: str, lang: str, steps: list[dict]) -> AgentAnswer:
        def call(name: str, fn, *a, **k):
            t0 = time.time()
            try:
                out = fn(*a, **k)
                err = None
            except Exception as e:
                out, err = None, str(e)
                raise
            finally:
                steps.append({"tool": name, "seconds": round(time.time() - t0, 3),
                              "error": err})
                self.log.add(name, {"args": [str(x)[:200] for x in a]}, out,
                             time.time() - t0, error=err)
            return out

        # 1. RAG: business definitions only (never numbers)
        glossary_hits = self.rag.retrieve(question, top_k=3)

        # 2. Metadata discovery
        tables = call("list_tables", tools.list_tables)
        measures = call("list_measures", tools.list_measures)
        model_context = {"tables": [t["name"] for t in tables],
                         "measures": [m["name"] for m in measures]}

        # 3. DAX generation, grounded in the discovered schema
        gen = call("generate_dax", tools.generate_dax_tool, question,
                   model_context, self.prev_context)
        dax, intent = gen["dax"], gen["intent"]

        # 4. Validation
        call("validate_dax", tools.validate_dax_tool, dax)

        # 5. Execution — one repair retry on failure
        try:
            results = call("execute_dax", tools.execute_dax_tool, dax)
        except Exception as first_error:
            repaired = self._repair_dax(intent)
            if repaired == dax:
                raise first_error
            dax = repaired
            steps.append({"tool": "repair_dax",
                          "seconds": 0, "error": None,
                          "note": f"first execution failed ({first_error}); "
                                  "retried with a simpler query"})
            call("validate_dax", tools.validate_dax_tool, dax)
            results = call("execute_dax", tools.execute_dax_tool, dax)
        self.usage.record_dax(results["row_count"])

        # 6. Analysis of executed results only
        analysis = call("analyze_query_results", tools.analyze_query_results_tool,
                        results, question)

        # 7. Compose the answer
        text = self._compose(question, lang, intent, dax, results, analysis,
                             glossary_hits)
        self.prev_context = {"metric": intent["metric"], "year": intent.get("year"),
                             "group_by": intent.get("group_by")}
        return AgentAnswer(question=question, answer=text, language=lang,
                           dax=dax, results=results, intent=intent,
                           analysis=analysis, steps=steps)

    def _repair_dax(self, intent: dict) -> str:
        """Simpler scalar fallback: one measure, one optional year filter."""
        metric = intent["metric"]
        year = intent.get("year")
        if year:
            return (f"EVALUATE\nROW(\n    \"{metric}\", "
                    f"CALCULATE([{metric}], YEAR('Date'[Date]) = {year})\n)")
        return f"EVALUATE\nROW(\n    \"{metric}\", [{metric}]\n)"

    # -- answer composition --------------------------------------------------
    def _compose(self, question, lang, intent, dax, results, analysis,
                 glossary_hits) -> str:
        metric = intent["metric"]
        fmt = MEASURES.get(metric, {}).get("format", "currency")
        year = intent.get("year")
        rows, cols = results["rows"], results["columns"]
        ar = lang == "ar"

        if not rows:
            return ("لا توجد بيانات مطابقة لهذا السؤال في النموذج."
                    if ar else
                    "No data in the model matches this question — the query "
                    "executed successfully but returned no rows. Check the "
                    "year, category or filter and try again.")

        lines: list[str] = []
        if intent.get("comparison") == "yoy" and len(cols) >= 2 and len(rows[0]) >= 2:
            cur, prev = float(rows[0][0]), float(rows[0][1])
            g = growth_rate(cur, prev)
            y = year or 2026
            if ar:
                lines.append(f"{metric} في {y}: {_fmt(cur, fmt)} EGP")
                lines.append(f"{metric} في {y - 1}: {_fmt(prev, fmt)} EGP")
                lines.append(f"النمو السنوي: {g:+.2f}%" if g is not None else "لا يمكن حساب النمو.")
            else:
                lines.append(f"{metric} in {y}: {_fmt(cur, fmt)} EGP")
                lines.append(f"{metric} in {y - 1}: {_fmt(prev, fmt)} EGP")
                lines.append(f"Year-over-year growth: {g:+.2f}%" if g is not None
                             else "Growth cannot be computed (prior-year value is zero).")
        elif len(rows) == 1 and len(cols) == 1:
            val = rows[0][0]
            suffix = f" in {year}" if year else ""
            if ar:
                lines.append(f"{metric}{' في ' + str(year) if year else ''}: "
                             f"{_fmt(val, fmt)} EGP")
            else:
                lines.append(f"{metric}{suffix}: {_fmt(val, fmt)} EGP")
        else:
            # tabular breakdown
            title = metric + (f" by {intent['group_by'][1]}" if intent.get("group_by") else "")
            if year:
                title += f" ({year})"
            lines.append(title + ":")
            total = analysis.get("total")
            for r in rows:
                label = str(r[0])
                val = _fmt(r[1], fmt) if len(r) > 1 else ""
                share = ""
                if total and len(r) > 1:
                    try:
                        share = f" ({float(r[1]) / total * 100:.1f}% of total)"
                    except (TypeError, ValueError, ZeroDivisionError):
                        pass
                lines.append(f"  • {label}: {val} EGP{share}")
            if total is not None and len(rows) > 1:
                lines.append(f"Total: {_fmt(total, fmt)} EGP")

        lines.append("")
        lines.append("Calculation: executed against the connected Power BI "
                     "Semantic Model (local test model)." if not ar else
                     "طريقة الحساب: تم التنفيذ على نموذج Power BI المتصل "
                     "(نموذج الاختبار المحلي).")
        lines.append("DAX executed:")
        lines.append(dax)

        text = "\n".join(lines)
        if isinstance(self.llm, RuleBasedLLM):
            return text
        # Hosted LLM: compose from the executed facts only, with strict
        # instructions not to invent or alter numbers.
        try:
            resp = self.llm.chat([
                {"role": "system", "content":
                 "You are a BI analyst. Rewrite the draft answer in clear, "
                 "professional language in the user's language. Use ONLY the "
                 "numbers in the draft — never invent, round differently, or "
                 "add figures. Keep the DAX query block exactly as given."},
                {"role": "user", "content": text},
            ])
            self.usage.record_llm(resp.prompt_tokens, resp.completion_tokens)
            return resp.text or text
        except Exception:
            return text  # LLM failure must not lose the executed answer
