"""SECOP Intelligence — Data Science Track.

Provides batch Entity Resolution (Colombian NIT + Splink/RapidFuzz + UT disaggregation),
auditable Ley 80/1150/1474 Red Flags, Hybrid Search (TF-IDF + SVD + DuckDB SQL filters),
Grounded Forensic RAG, and automated evaluation suites.
"""

from __future__ import annotations

__all__ = [
    "entity_resolution",
    "red_flags",
    "hybrid_search",
    "evals",
]
