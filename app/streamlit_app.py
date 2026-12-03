"""Streamlit frontend — conversational BI chat over the connected model.

Run:  streamlit run app/streamlit_app.py
Works out of the box in LOCAL mode (sample data, no credentials).
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from powerbi_ai_agent.agent.orchestrator import Orchestrator  # noqa: E402
from powerbi_ai_agent.config import settings  # noqa: E402
from powerbi_ai_agent.connectors.local import LocalTabularConnector  # noqa: E402
from powerbi_ai_agent.llm.providers import build_llm  # noqa: E402

st.set_page_config(page_title="Power BI AI Data Analyst", page_icon="📊",
                   layout="wide")

EXAMPLES_EN = [
    "What was the total revenue in 2026?",
    "What is the total profit in 2025?",
    "Show revenue by category in 2026",
    "What are the top 5 products by revenue?",
    "Compare total revenue 2026 vs 2025 (YoY)",
    "Show revenue by region",
]
EXAMPLES_AR = [
    "ما هو إجمالي الإيرادات في 2026؟",
    "ما هو إجمالي الربح في 2025؟",
    "اعرض الإيرادات حسب الفئة في 2026",
    "ما هي أعلى 5 منتجات من حيث الإيرادات؟",
    "قارن إجمالي الإيرادات بين 2026 و 2025",
    "اعرض الإيرادات حسب المنطقة",
]


@st.cache_resource
def get_orchestrator():
    connector = LocalTabularConnector(settings.sample_data_dir)
    return Orchestrator(connector, llm=build_llm(settings), settings=settings)


def main():
    orch = get_orchestrator()
    st.sidebar.title("⚙️ Model settings")
    st.sidebar.markdown(f"**Mode:** `{settings.pbi_mode}` (local test model)")
    st.sidebar.markdown(f"**LLM provider:** `{settings.llm_provider}`")
    st.sidebar.markdown("**Tables:** " + ", ".join(
        t["name"] for t in orch.connector.list_tables()))
    st.sidebar.markdown("**Measures:** " + ", ".join(
        m["name"] for m in orch.connector.list_measures()))
    lang = st.sidebar.radio("Language / اللغة", ["English", "العربية"],
                            horizontal=True)
    st.sidebar.info(
        "Local mode uses the built-in sample dataset (1,580 orders, "
        "2024–2026). Set PBI_MODE=rest in .env to connect a live Power BI "
        "model — see docs/POWERBI_SETUP.md.")
    if st.sidebar.button("Clear conversation"):
        st.session_state.messages = []
        orch.history.clear()
        orch.prev_context = {}

    st.title("📊 Power BI AI Data Analyst Agent")
    st.caption("Ask in English or Arabic — every number comes from a DAX "
               "query executed against the model, and the DAX is shown.")

    if "messages" not in st.session_state:
        st.session_state.messages = []

    examples = EXAMPLES_AR if lang == "العربية" else EXAMPLES_EN
    cols = st.columns(3)
    for i, ex in enumerate(examples):
        if cols[i % 3].button(ex, key=f"ex{i}"):
            st.session_state.messages.append({"role": "user", "content": ex})

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("dax"):
                with st.expander("🔍 DAX executed"):
                    st.code(msg["dax"], language="dax")
            if msg.get("results"):
                res = msg["results"]
                if res["rows"]:
                    st.dataframe(res["rows"], use_container_width=True)
                    try:
                        import pandas as pd
                        df = pd.DataFrame(res["rows"], columns=res["columns"])
                        num = df.select_dtypes("number")
                        if len(df) > 1 and len(num.columns) >= 1:
                            st.bar_chart(df.set_index(df.columns[0])[num.columns[0]])
                    except Exception:
                        pass

    question = st.chat_input("Ask about your data… / اسأل عن بياناتك…")
    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Discovering the model, generating DAX, executing…"):
                ans = orch.ask(question)
            if ans.error:
                st.error(f"❌ {ans.error}")
                st.session_state.messages.append(
                    {"role": "assistant", "content": f"❌ {ans.error}"})
            else:
                st.markdown(ans.answer)
                with st.expander("🔍 DAX executed", expanded=True):
                    st.code(ans.dax or "", language="dax")
                if ans.results and ans.results["rows"]:
                    st.dataframe(ans.results["rows"], use_container_width=True)
                    try:
                        import pandas as pd
                        df = pd.DataFrame(ans.results["rows"],
                                          columns=ans.results["columns"])
                        num = df.select_dtypes("number")
                        if len(df) > 1 and len(num.columns) >= 1:
                            st.bar_chart(df.set_index(df.columns[0])[num.columns[0]])
                    except Exception:
                        pass
                st.caption(" • ".join(
                    f"{s['tool']} ({s['seconds']}s)" + (" ⚠️ " + s["error"] if s.get("error") else "")
                    for s in ans.steps))
                st.session_state.messages.append(
                    {"role": "assistant", "content": ans.answer,
                     "dax": ans.dax, "results": ans.results})


if __name__ == "__main__":
    main()
