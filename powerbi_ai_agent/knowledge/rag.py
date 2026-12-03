"""Business glossary (EN/AR) and a lightweight TF-IDF/keyword RAG layer.

RAG here is deliberately small and local: it retrieves *definitions and
documentation* to ground the agent's wording. It is NEVER a substitute
for executing a DAX query — numbers always come from execution.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

_GLOSSARY_PATH = Path(__file__).parent / "data" / "glossary.json"


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9\u0600-\u06ff]+", (text or "").lower())


class Glossary:
    def __init__(self, path: str | Path = _GLOSSARY_PATH):
        with open(path, encoding="utf-8") as f:
            self.terms: list[dict] = json.load(f)["terms"]

    def search(self, keyword: str, top_k: int = 5) -> list[dict]:
        """Keyword search over term names, synonyms and definitions."""
        q = _tokens(keyword)
        scored = []
        for t in self.terms:
            hay = " ".join([t["term"], t.get("ar", ""), t["definition"]]
                           + t.get("synonyms_en", []) + t.get("synonyms_ar", []))
            hay_tokens = set(_tokens(hay))
            score = sum(1 for tok in q if tok in hay_tokens)
            # substring bonus for Arabic / partial matches
            score += sum(0.5 for tok in q if tok and tok in hay.lower())
            if score:
                scored.append((score, t))
        scored.sort(key=lambda x: -x[0])
        return [t for _, t in scored[:top_k]]

    def all_terms(self) -> list[dict]:
        return self.terms


class SimpleRAG:
    """TF-IDF retrieval over a list of text documents (glossary entries +
    any markdown docs the user adds). No external embeddings needed."""

    def __init__(self, documents: list[dict]):
        # each document: {"id": str, "text": str, "source": str}
        self.documents = documents
        self._df: Counter = Counter()
        self._doc_tokens: list[list[str]] = []
        for d in documents:
            toks = set(_tokens(d["text"]))
            self._doc_tokens.append(list(toks))
            self._df.update(toks)
        self._n = max(len(documents), 1)

    def _idf(self, tok: str) -> float:
        return math.log((self._n + 1) / (self._df.get(tok, 0) + 1)) + 1.0

    def retrieve(self, query: str, top_k: int = 3) -> list[dict]:
        q = Counter(_tokens(query))
        scored = []
        for doc, toks in zip(self.documents, self._doc_tokens):
            tf = Counter(toks)
            score = sum(q[tok] * tf.get(tok, 0) * self._idf(tok) for tok in q)
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda x: -x[0])
        return [{"score": round(s, 3), **d} for s, d in scored[:top_k]]


def build_default_rag(extra_docs: list[dict] | None = None) -> SimpleRAG:
    glossary = Glossary()
    docs = [
        {"id": f"glossary:{t['term']}", "text": f"{t['term']} ({t.get('ar','')}): {t['definition']}",
         "source": "glossary.json"}
        for t in glossary.all_terms()
    ]
    docs += extra_docs or []
    return SimpleRAG(docs)
