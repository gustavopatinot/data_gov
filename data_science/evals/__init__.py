"""Automated evaluation suites for Entity Resolution and Grounded Forensic RAG."""

from __future__ import annotations

from data_science.evals.eval_entity_resolution import evaluate_entity_resolution
from data_science.evals.verify_rag import verify_rag_grounding

__all__ = [
    "evaluate_entity_resolution",
    "verify_rag_grounding",
]
