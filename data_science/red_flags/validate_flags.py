"""Calibration & sensitivity validator implementing the `validate-red-flags` skill.

Usage:
    python -m data_science.red_flags.validate_flags --db-path data/secop.duckdb --fixtures-dir fixtures
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from data_science.red_flags.rules import RULE_METADATA, RuleThresholds, evaluate_red_flags

MIN_PRECISION = 0.80
MIN_RECALL = 0.85
MAX_FPR = 0.15


def _safe_div(num: int, den: int) -> float:
    return float(num) / float(den) if den > 0 else 0.0


def _compute_pair_metrics(
    predicted_pairs: set[tuple[str, str]],
    gt_pairs: set[tuple[str, str]],
    all_contract_ids: set[str],
) -> dict[str, Any]:
    tp = len(predicted_pairs & gt_pairs)
    fp = len(predicted_pairs - gt_pairs)
    fn = len(gt_pairs - predicted_pairs)

    gt_flagged_contracts = {cid for cid, _ in gt_pairs}
    pred_flagged_contracts = {cid for cid, _ in predicted_pairs}
    clean_contracts = all_contract_ids - gt_flagged_contracts
    false_positive_contracts = pred_flagged_contracts & clean_contracts

    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = (
        (2.0 * precision * recall / (precision + recall))
        if (precision + recall) > 0
        else 0.0
    )
    fpr = _safe_div(len(false_positive_contracts), len(clean_contracts))

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "fpr": round(fpr, 4),
        "clean_contracts_total": len(clean_contracts),
        "clean_contracts_false_positives": len(false_positive_contracts),
    }


def validate_red_flags(
    db_path: Path,
    fixtures_dir: Path,
) -> dict[str, Any]:
    """Run full calibration, lineage verification, and ±10% sensitivity analysis."""
    gt_path = fixtures_dir / "ground_truth_red_flags.json"
    gt_data = json.loads(gt_path.read_text(encoding="utf-8"))
    labeled_map: dict[str, list[str]] = gt_data["labeled_flagged_contracts"]
    gt_pairs: set[tuple[str, str]] = {
        (cid, rule_id)
        for cid, rules in labeled_map.items()
        for rule_id in rules
    }

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        all_contract_ids = {
            str(r[0])
            for r in con.execute("SELECT id_contrato FROM gold_contracts").fetchall()
        }

        stored_rows = con.execute(
            """
            SELECT
                id_contrato,
                rule_id,
                rule_sql_hash,
                dataset_version,
                cutoff_date,
                lineage_hash
            FROM main.gold_red_flags
            """
        ).fetchall()

        predicted_pairs = {(str(r[0]), str(r[1])) for r in stored_rows}
        overall = _compute_pair_metrics(predicted_pairs, gt_pairs, all_contract_ids)

        # Lineage completeness audit
        total_stored = len(stored_rows)
        valid_lineage = sum(
            1
            for r in stored_rows
            if all(val is not None and str(val).strip() != "" for val in r)
            and len(str(r[2])) == 64
            and len(str(r[5])) == 64
        )
        lineage_completeness = _safe_div(valid_lineage, total_stored) if total_stored > 0 else 0.0

        # Per-rule breakdown
        per_rule: dict[str, dict[str, Any]] = {}
        for rule_id in sorted(RULE_METADATA.keys()):
            r_pred = {p for p in predicted_pairs if p[1] == rule_id}
            r_gt = {p for p in gt_pairs if p[1] == rule_id}
            per_rule[rule_id] = _compute_pair_metrics(r_pred, r_gt, all_contract_ids)

        # Sensitivity perturbation analysis (-10%, base, +10%)
        base_th = RuleThresholds()
        sensitivity: dict[str, dict[str, Any]] = {}
        base_count = len(stored_rows)
        for label, factor in [
            ("minus_10_pct", Decimal("0.90")),
            ("base", Decimal("1.00")),
            ("plus_10_pct", Decimal("1.10")),
        ]:
            th = base_th if factor == Decimal("1.00") else base_th.scaled(factor)
            perturbed_flags = evaluate_red_flags(con, thresholds=th)
            p_pairs = {(f["id_contrato"], f["rule_id"]) for f in perturbed_flags}
            p_metrics = _compute_pair_metrics(p_pairs, gt_pairs, all_contract_ids)
            delta_alerts = len(perturbed_flags) - base_count
            delta_pct = round(_safe_div(delta_alerts, max(1, base_count)) * 100.0, 2)
            sensitivity[label] = {
                "total_alerts": len(perturbed_flags),
                "delta_alerts": delta_alerts,
                "delta_pct": delta_pct,
                "precision": p_metrics["precision"],
                "recall": p_metrics["recall"],
                "fpr": p_metrics["fpr"],
            }
    finally:
        con.close()

    passed = (
        overall["precision"] >= MIN_PRECISION
        and overall["recall"] >= MIN_RECALL
        and overall["fpr"] <= MAX_FPR
        and lineage_completeness == 1.0
        and all(s["fpr"] <= MAX_FPR for s in sensitivity.values())
    )

    return {
        "passed": passed,
        "thresholds_required": {
            "min_precision": MIN_PRECISION,
            "min_recall": MIN_RECALL,
            "max_fpr": MAX_FPR,
            "min_lineage_completeness": 1.0,
        },
        "total_contracts": len(all_contract_ids),
        "total_flags": total_stored,
        "lineage_completeness": round(lineage_completeness, 4),
        "overall": overall,
        "per_rule": per_rule,
        "sensitivity": sensitivity,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate SECOP Red Flag calibration, lineage, and ±10% sensitivity."
    )
    parser.add_argument("--db-path", type=Path, required=True, help="Path to Gold DuckDB database")
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path("fixtures"),
        help="Path to fixtures directory containing ground_truth_red_flags.json",
    )
    args = parser.parse_args(argv)

    report = validate_red_flags(db_path=args.db_path, fixtures_dir=args.fixtures_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
