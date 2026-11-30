"""Grounded Forensic RAG evaluator implementing the `verify-rag-grounding` skill.

Usage:
    python -m data_science.evals.verify_rag --db-path data/secop.duckdb --questions fixtures/rag_eval_questions.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from data_science.common import CENT, normalize_text, to_decimal
from data_science.hybrid_search.index import HybridSearchEngine
from data_science.hybrid_search.rag import answer_forensic_question

MAX_P95_LATENCY_MS = 500.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def verify_rag_grounding(
    db_path: Path,
    questions_path: Path,
    index_path: Path | None = None,
) -> dict[str, Any]:
    """Run forensic RAG benchmark verifying 100% citation, decimal, and refusal fidelity."""
    questions: list[dict[str, Any]] = json.loads(questions_path.read_text(encoding="utf-8"))

    resolved_index = index_path
    if resolved_index is None:
        candidate = db_path.parent / "hybrid_index.joblib"
        if candidate.exists():
            resolved_index = candidate

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        # Build or load the index once (mirrors warm production serving)
        if resolved_index is not None and resolved_index.exists():
            engine = HybridSearchEngine.load_or_build(db_path=db_path, index_path=resolved_index)
        else:
            engine = HybridSearchEngine.build_from_connection(con)

        # Preload authoritative DuckDB contract values for verification
        db_contracts = {
            str(r[0]): (to_decimal(r[1], CENT), to_decimal(r[2], CENT))
            for r in con.execute(
                "SELECT id_contrato, valor_total, valor_adiciones FROM gold_contracts"
            ).fetchall()
        }

        total_citations = 0
        verified_citations = 0
        total_amount_checks = 0
        exact_amount_matches = 0

        answerable_total = 0
        answerable_passed = 0
        refusal_total = 0
        refusal_passed = 0
        latencies_ms: list[float] = []
        per_question: list[dict[str, Any]] = []

        for q in questions:
            qid = str(q["id"])
            qtext = str(q["question"])
            filters = q.get("filters") or {}
            expect_grounded = bool(q["expect_grounded"])
            expected_keywords = [str(kw) for kw in q.get("expected_keywords", [])]

            resp = answer_forensic_question(
                qtext,
                con=con,
                engine=engine,
                departamento=filters.get("departamento"),
                codigo_unspsc=filters.get("codigo_unspsc"),
                only_flagged=bool(filters.get("only_flagged", False)),
                top_k=5,
            )

            latencies_ms.append(float(resp["latency_ms"]))
            citations = resp["citations"]
            grounded = bool(resp["grounded"])
            answer_norm = normalize_text(resp["answer"])

            # Verify every cited id_contrato and exact DECIMAL(18,2) amount against DuckDB
            q_cit_ok = True
            q_amt_ok = True
            for cit in citations:
                total_citations += 1
                cid = str(cit["id_contrato"])
                if cid in db_contracts:
                    verified_citations += 1
                    db_val_tot, db_val_add = db_contracts[cid]
                    total_amount_checks += 2
                    if Decimal(str(cit["valor_total"])) == db_val_tot:
                        exact_amount_matches += 1
                    else:
                        q_amt_ok = False
                    if Decimal(str(cit["valor_adiciones"])) == db_val_add:
                        exact_amount_matches += 1
                    else:
                        q_amt_ok = False
                else:
                    q_cit_ok = False
                    q_amt_ok = False

            missing_keywords = [
                kw for kw in expected_keywords if normalize_text(kw) not in answer_norm
            ]

            if expect_grounded:
                answerable_total += 1
                q_passed = (
                    grounded
                    and len(citations) > 0
                    and q_cit_ok
                    and q_amt_ok
                    and len(missing_keywords) == 0
                )
                if q_passed:
                    answerable_passed += 1
            else:
                refusal_total += 1
                q_passed = (
                    (not grounded)
                    and len(citations) == 0
                    and bool(resp.get("refusal_reason"))
                )
                if q_passed:
                    refusal_passed += 1

            per_question.append(
                {
                    "id": qid,
                    "expect_grounded": expect_grounded,
                    "grounded": grounded,
                    "citations_count": len(citations),
                    "cited_ids": [c["id_contrato"] for c in citations],
                    "citations_verified": q_cit_ok,
                    "amounts_exact": q_amt_ok,
                    "missing_keywords": missing_keywords,
                    "latency_ms": resp["latency_ms"],
                    "passed": q_passed,
                }
            )
    finally:
        con.close()

    citation_rate = (
        float(verified_citations) / float(total_citations) if total_citations > 0 else 1.0
    )
    amount_rate = (
        float(exact_amount_matches) / float(total_amount_checks)
        if total_amount_checks > 0
        else 1.0
    )
    answerable_rate = (
        float(answerable_passed) / float(answerable_total) if answerable_total > 0 else 1.0
    )
    refusal_rate = (
        float(refusal_passed) / float(refusal_total) if refusal_total > 0 else 1.0
    )
    p50_ms = _percentile(latencies_ms, 50.0)
    p95_ms = _percentile(latencies_ms, 95.0)

    passed = (
        citation_rate == 1.0
        and amount_rate == 1.0
        and answerable_rate == 1.0
        and refusal_rate == 1.0
        and p95_ms < MAX_P95_LATENCY_MS
    )

    return {
        "passed": passed,
        "total_questions": len(questions),
        "citation_verification_rate": round(citation_rate, 4),
        "exact_decimal_amount_rate": round(amount_rate, 4),
        "answerable_accuracy": round(answerable_rate, 4),
        "safe_refusal_rate": round(refusal_rate, 4),
        "p50_latency_ms": p50_ms,
        "p95_latency_ms": p95_ms,
        "max_p95_latency_ms": MAX_P95_LATENCY_MS,
        "total_citations_verified": verified_citations,
        "total_citations": total_citations,
        "results": per_question,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify 100% Grounded Forensic RAG citations, decimal exactness, and safe refusal."
    )
    parser.add_argument("--db-path", type=Path, required=True, help="Path to Gold DuckDB database")
    parser.add_argument(
        "--questions",
        type=Path,
        default=Path("fixtures/rag_eval_questions.json"),
        help="Path to rag_eval_questions.json",
    )
    parser.add_argument(
        "--index-path",
        type=Path,
        default=None,
        help="Optional path to persisted hybrid_index.joblib",
    )
    args = parser.parse_args(argv)

    report = verify_rag_grounding(
        db_path=args.db_path,
        questions_path=args.questions,
        index_path=args.index_path,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
