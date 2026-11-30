"""Entity Resolution & UT Disaggregation evaluator against fixtures/ground_truth_entities.json.

Usage:
    python -m data_science.evals.eval_entity_resolution --db-path data/secop.duckdb --fixtures-dir fixtures
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from data_science.common import CENT, to_decimal


def evaluate_entity_resolution(
    db_path: Path,
    fixtures_dir: Path,
) -> dict[str, Any]:
    """Evaluate canonical supplier resolution, alias clustering, and UT disaggregation accuracy."""
    gt = json.loads((fixtures_dir / "ground_truth_entities.json").read_text(encoding="utf-8"))
    expected_suppliers: list[dict[str, Any]] = gt["expected_canonical_suppliers"]
    expected_consortia: list[dict[str, Any]] = gt["expected_consortia"]

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        entity_rows = con.execute(
            """
            SELECT
                entity_id,
                nit_canonical,
                dv_valido,
                canonical_name,
                entity_type,
                aliases_json,
                tiene_sancion_paco,
                cluster_confidence
            FROM main.gold_resolved_entities
            """
        ).fetchall()

        ut_rows = con.execute(
            """
            SELECT
                u.id_contrato,
                u.consortium_entity_id,
                e.nit_canonical AS consortium_nit,
                u.member_nit_canonical,
                u.porcentaje_participacion,
                u.valor_participacion_cop,
                c.valor_total
            FROM main.gold_ut_memberships u
            JOIN main.gold_resolved_entities e ON u.consortium_entity_id = e.entity_id
            JOIN gold_contracts c ON u.id_contrato = c.id_contrato
            """
        ).fetchall()
    finally:
        con.close()

    suppliers_by_nit: dict[str, dict[str, Any]] = {}
    consortia_by_nit: dict[str, dict[str, Any]] = {}
    for eid, nit, dv_ok, cname, etype, aliases_j, sanc, conf in entity_rows:
        rec = {
            "entity_id": str(eid),
            "nit_canonical": str(nit),
            "dv_valido": bool(dv_ok),
            "canonical_name": str(cname),
            "entity_type": str(etype),
            "aliases": set(json.loads(str(aliases_j))),
            "tiene_sancion_paco": bool(sanc),
            "cluster_confidence": float(to_decimal(conf, Decimal("0.0001"))),
        }
        if etype == "SUPPLIER":
            suppliers_by_nit[str(nit)] = rec
        elif etype == "CONSORTIUM_UT":
            consortia_by_nit[str(nit)] = rec

    # Supplier resolution metrics (exact NIT + canonical name + sanctioned flag + alias recall)
    gt_sup_nits = {s["nit_canonical"] for s in expected_suppliers}
    pred_sup_nits = set(suppliers_by_nit.keys())

    tp_sup = 0
    alias_hits = 0
    alias_total = 0
    sanction_matches = 0
    for exp in expected_suppliers:
        nit = exp["nit_canonical"]
        exp_aliases = set(exp["aliases"])
        alias_total += len(exp_aliases)
        pred = suppliers_by_nit.get(nit)
        if pred is not None:
            if pred["canonical_name"] == exp["canonical_name"]:
                tp_sup += 1
            alias_hits += len(exp_aliases & pred["aliases"])
            if pred["tiene_sancion_paco"] == bool(exp["sanctioned"]):
                sanction_matches += 1

    fp_sup = len(pred_sup_nits - gt_sup_nits)
    fn_sup = len(expected_suppliers) - tp_sup
    precision = float(tp_sup) / float(tp_sup + fp_sup) if (tp_sup + fp_sup) > 0 else 0.0
    recall = float(tp_sup) / float(tp_sup + fn_sup) if (tp_sup + fn_sup) > 0 else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # Consortium & UT disaggregation accuracy
    ut_members_by_cons_nit: dict[str, set[str]] = {}
    contract_pct_sums: dict[str, Decimal] = {}
    contract_val_sums: dict[str, Decimal] = {}
    contract_totals: dict[str, Decimal] = {}
    for cid, _ceid, cnit, mnit, pct, val_part, val_tot in ut_rows:
        ut_members_by_cons_nit.setdefault(str(cnit), set()).add(str(mnit))
        contract_pct_sums[str(cid)] = contract_pct_sums.get(str(cid), Decimal("0.00")) + to_decimal(pct, CENT)
        contract_val_sums[str(cid)] = contract_val_sums.get(str(cid), Decimal("0.00")) + to_decimal(val_part, CENT)
        contract_totals[str(cid)] = to_decimal(val_tot, CENT)

    consortia_exact = 0
    sanction_propagated_ok = True
    sanctioned_supplier_nits = {s["nit_canonical"] for s in expected_suppliers if s["sanctioned"]}

    for exp_c in expected_consortia:
        cnit = exp_c["nit_canonical"]
        exp_members = set(exp_c["member_nits"])
        pred_c = consortia_by_nit.get(cnit)
        pred_members = ut_members_by_cons_nit.get(cnit, set())
        if pred_c and pred_c["canonical_name"] == exp_c["canonical_name"] and pred_members == exp_members:
            consortia_exact += 1
        expected_propagated = bool(exp_members & sanctioned_supplier_nits)
        if pred_c is None or pred_c["tiene_sancion_paco"] != expected_propagated:
            sanction_propagated_ok = False

    ut_decimal_exact = all(
        contract_pct_sums[cid] == Decimal("100.00")
        and contract_val_sums[cid] == contract_totals[cid]
        for cid in contract_totals
    )

    ut_disagg_accuracy = (
        float(consortia_exact) / float(len(expected_consortia))
        if expected_consortia
        else 1.0
    )

    passed = (
        f1 >= 0.95
        and ut_disagg_accuracy == 1.0
        and ut_decimal_exact
        and sanction_propagated_ok
    )

    return {
        "passed": passed,
        "supplier_resolution": {
            "expected": len(expected_suppliers),
            "predicted": len(pred_sup_nits),
            "tp": tp_sup,
            "fp": fp_sup,
            "fn": fn_sup,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "alias_coverage": round(float(alias_hits) / float(max(1, alias_total)), 4),
            "sanction_accuracy": round(
                float(sanction_matches) / float(max(1, len(expected_suppliers))), 4
            ),
        },
        "ut_disaggregation": {
            "expected_consortia": len(expected_consortia),
            "exact_consortia_matched": consortia_exact,
            "accuracy": round(ut_disagg_accuracy, 4),
            "ut_contracts_checked": len(contract_totals),
            "decimal_sum_exact": ut_decimal_exact,
            "paco_sanction_propagation_verified": sanction_propagated_ok,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate SECOP Entity Resolution and UT disaggregation accuracy."
    )
    parser.add_argument("--db-path", type=Path, required=True, help="Path to Gold DuckDB database")
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path("fixtures"),
        help="Path to fixtures directory containing ground_truth_entities.json",
    )
    args = parser.parse_args(argv)

    report = evaluate_entity_resolution(db_path=args.db_path, fixtures_dir=args.fixtures_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
