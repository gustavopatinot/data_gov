"""End-to-end Data Science batch orchestrator for SECOP Intelligence.

Pipeline stages:
1. Entity Resolution + UT/Consorcio disaggregation + Contract Graph (`gold_resolved_entities`,
   `gold_ut_memberships`, `gold_entity_graph_edges`)
2. Auditable Ley 80/1150/1474 Red Flag Engine + Risk Scoring (`gold_red_flags`,
   `gold_entity_risk_scores`)
3. Market Concentration (HHI/CR4) & Good Procurement Scoring (`gold_market_concentration`,
   `gold_procurement_scores`)
4. PPDS Data Quality Business Rules Monitor (`gold_data_quality_metrics`)
5. Hybrid Search Index build & persistence (`<data_dir>/hybrid_index.joblib`)
6. Strict PyArrow DECIMAL Gold Parquet export for all 8 DS tables (`<data_dir>/gold/*.parquet`)
7. Automated Evals summary (ER, Red Flags calibration, Forensic RAG grounding)

Usage:
    python -m data_science.run_batch --db-path data/secop.duckdb --data-dir data --fixtures-dir fixtures
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import duckdb

from data_science.common import export_gold_table_to_parquet
from data_science.data_quality.ppds_quality import run_ppds_data_quality
from data_science.entity_resolution.resolver import run_entity_resolution
from data_science.evals.eval_entity_resolution import evaluate_entity_resolution
from data_science.evals.verify_rag import verify_rag_grounding
from data_science.hybrid_search.index import HybridSearchEngine
from data_science.markets.analytics import run_market_and_procurement_scores
from data_science.red_flags.rules import run_red_flags
from data_science.red_flags.validate_flags import validate_red_flags

DS_GOLD_TABLES: tuple[str, ...] = (
    "gold_resolved_entities",
    "gold_ut_memberships",
    "gold_entity_graph_edges",
    "gold_red_flags",
    "gold_entity_risk_scores",
    "gold_market_concentration",
    "gold_procurement_scores",
    "gold_data_quality_metrics",
)


def run_ds_batch(
    *,
    db_path: Path,
    data_dir: Path,
    fixtures_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute full DS batch materialization, Parquet export, index build, and evals."""
    t0 = time.perf_counter()
    gold_dir = data_dir / "gold"
    index_path = data_dir / "hybrid_index.joblib"

    con = duckdb.connect(str(db_path))
    try:
        er_counts = run_entity_resolution(con, fixtures_dir=fixtures_dir)
        rf_counts = run_red_flags(con)
        market_counts = run_market_and_procurement_scores(con)
        dq_counts = run_ppds_data_quality(con)

        # Build & persist Hybrid Search Index
        engine = HybridSearchEngine.build_from_connection(con)
        saved_index = engine.save(index_path)

        # Export all 8 DS Gold tables to Parquet with strict PyArrow DECIMAL schemas
        parquet_files: dict[str, str] = {}
        for tbl in DS_GOLD_TABLES:
            out_path = export_gold_table_to_parquet(con, tbl, gold_dir)
            parquet_files[tbl] = str(out_path)
    finally:
        con.close()

    eval_summary: dict[str, Any] = {}
    if fixtures_dir and fixtures_dir.exists():
        if (fixtures_dir / "ground_truth_entities.json").exists():
            eval_summary["entity_resolution"] = evaluate_entity_resolution(
                db_path=db_path, fixtures_dir=fixtures_dir
            )
        if (fixtures_dir / "ground_truth_red_flags.json").exists():
            eval_summary["red_flags"] = validate_red_flags(
                db_path=db_path, fixtures_dir=fixtures_dir
            )
        if (fixtures_dir / "rag_eval_questions.json").exists():
            eval_summary["rag_grounding"] = verify_rag_grounding(
                db_path=db_path,
                questions_path=fixtures_dir / "rag_eval_questions.json",
                index_path=saved_index,
            )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    all_evals_passed = all(v.get("passed", True) for v in eval_summary.values())

    return {
        "status": "ok" if all_evals_passed else "eval_failed",
        "db_path": str(db_path),
        "hybrid_index_path": str(saved_index),
        "table_counts": {**er_counts, **rf_counts, **market_counts, **dq_counts},
        "parquet_exports": parquet_files,
        "evals": eval_summary,
        "elapsed_ms": elapsed_ms,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run SECOP Intelligence Data Science batch track.")
    parser.add_argument("--db-path", type=Path, default=Path("data/secop.duckdb"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--fixtures-dir", type=Path, default=Path("fixtures"))
    args = parser.parse_args(argv)

    summary = run_ds_batch(
        db_path=args.db_path,
        data_dir=args.data_dir,
        fixtures_dir=args.fixtures_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
