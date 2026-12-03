# Reference Research — stakpak/genai-agent-hackathon-cairo-2025

Cloned read-only (`git clone --depth 1`, `/tmp/genai-ref`) and studied;
no code was copied. The repository contains two workshops plus slides:

- `technical_workshops/private_tutor_llm_app/Technical_Workshop_1.ipynb`
  (23 cells) — a "Private Tutor" LLM app.
- `technical_workshops/coder_agent/coder_agent.py` — a from-scratch coding
  agent (~300 lines).
- `material/GenAI Agent Hackathon Tutorials.pdf` — workshop slides.

## What the tutor app taught us

1. **Multi-pass LLM workflows.** The app chains distinct LLM passes:
   prompt-engineered answer → RAG retrieval → draft → conditional
   tool call (translate to Egyptian Arabic) → final answer. We adopted
   the same staged structure, but our passes are *analytical*:
   intent → metadata → DAX → validate → execute → analyse → answer.
2. **RAG as grounding, not as the answer.** A tiny keyword knowledge
   base (physics formulas) is retrieved and injected into the prompt to
   reduce hallucination. We copied the *pattern* (small local KB, no
   vector DB required) but restricted its role: in our agent RAG only
   supplies business *definitions*; numbers never come from RAG.
3. **Tool calling with conditional logic.** A function schema
   (`gpt_to_egyptian`) is declared; the LLM decides whether to call it
   based on the request, the app executes it, and feeds the result back.
   We use the same declare → decide → execute → feed-back loop, with 12
   analytical tools instead of one translation tool.
4. **Token-cost tracking.** The notebook prices `gpt-4o-mini` calls
   (input/output per 1M tokens). We kept this: `logging_usage.py`
   tracks prompt/completion tokens and estimated USD per run.

## What the coder agent taught us

5. **Explicit iteration loop with a goal check.** `loop()` runs until
   `is_goal_achieved()` (assistant reply with no tool calls) or a
   100-message cap. We adopted a bounded loop (`AGENT_MAX_STEPS = 8`)
   with a clear termination condition, plus one repair retry.
6. **Tool results as messages.** Each tool's output is appended as a
   `tool` message so the LLM reasons over real observations. Same in
   our orchestrator (tool trace is also returned to the UI).
7. **Human approval before side effects.** The coder agent asks
   `(y/n)` before `edit_file` / `run_command`. We took the *principle*
   further: our agent has no side-effect tools at all — it cannot edit
   files or run commands, only read a model and run read-only DAX.

## What we deliberately did differently

| Reference repo | This project |
|---|---|
| Single OpenAI client, API key in Colab secrets | Provider abstraction: OpenAI-compatible, Ollama, deterministic RuleBased fallback; env-only credentials |
| RAG is the source of facts | RAG is definitions only; facts come from executed DAX |
| Agent can run arbitrary shell commands | No shell/file tools; read-only DAX allowlist; injection guard on tool outputs |
| Notebook / CLI demo | FastAPI backend + Streamlit UI, tests, CI-ready packaging |
| No tests | 43 pytest tests asserting exact executed numbers vs independent ground truth |
| Hardcoded model (`gpt-4.1`) | Configurable model, timeout, result limits, token tracking |

## Verdict

The reference repo is a good *pedagogical* map of agent concepts
(prompting → RAG → tools → loops). This project is an original
implementation of those concepts specialised for Power BI analytics,
with the safety and verification properties a real BI tool needs.
