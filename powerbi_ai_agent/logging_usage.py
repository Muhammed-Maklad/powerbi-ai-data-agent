"""Execution logs and token-usage tracking (in-memory + optional JSONL file).

No secrets are ever written here: DAX text is logged, but access tokens
and API keys are never logged.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class UsageTracker:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    dax_executions: int = 0
    dax_rows_returned: int = 0
    dax_errors: int = 0
    estimated_cost_usd: float = 0.0

    # gpt-4o-mini style pricing used as a documented estimate only.
    PRICE_INPUT_PER_1M: float = 0.15
    PRICE_OUTPUT_PER_1M: float = 0.60

    def record_llm(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.llm_calls += 1
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.estimated_cost_usd += (
            prompt_tokens * self.PRICE_INPUT_PER_1M / 1_000_000
            + completion_tokens * self.PRICE_OUTPUT_PER_1M / 1_000_000
        )

    def record_dax(self, rows: int, error: bool = False) -> None:
        self.dax_executions += 1
        self.dax_rows_returned += rows
        if error:
            self.dax_errors += 1

    def summary(self) -> dict:
        return {
            "llm_calls": self.llm_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "dax_executions": self.dax_executions,
            "dax_rows_returned": self.dax_rows_returned,
            "dax_errors": self.dax_errors,
        }


@dataclass
class ExecutionLog:
    """One agent run: every tool call, its inputs (no secrets), outputs
    (truncated), timing and errors — the audit trail for an answer."""
    entries: list[dict[str, Any]] = field(default_factory=list)

    def add(self, tool: str, args: dict, result: Any, seconds: float,
            error: str | None = None, injection_flagged: bool = False) -> None:
        text = str(result)
        self.entries.append({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tool": tool,
            "args": args,
            "result_preview": text[:1000],
            "seconds": round(seconds, 3),
            "error": error,
            "injection_flagged": injection_flagged,
        })

    def to_jsonl(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            for e in self.entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return p
