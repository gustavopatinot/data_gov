"""Tests for Ley 80/1150/1474 Red Flag rules, lineage, risk scores, and sensitivity validator."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import duckdb

from data_science.red_flags.rules import RULE_METADATA, classify_risk_tier, compute_rule_sql_hash
from data_science.red_flags.validate_flags import main as validate_flags_main
from data_science.red_flags.validate_flags import validate_red_flags


def test_red_flags_and_risk_tables_match_contract_schema(ds_batch_env: dict[str, Path]) -> None:
    contract = json.loads(
        (ds_batch_env["contracts_dir"] / "gold_analytics.schema.json").read_text(encoding="utf-8")
    )
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        for table_name in ("gold_red_flags", "gold_entity_risk_scores"):
            expected_cols = contract["tables"][table_name]["columns"]
            actual_rows = con.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'main' AND table_name = ?
                ORDER BY ordinal_position
                """,
                [table_name],
            ).fetchall()
            actual_cols = {name: dtype for name, dtype in actual_rows}
            assert list(actual_cols.keys()) == list(expected_cols.keys())
            for col_name, exp_type in expected_cols.items():
                assert actual_cols[col_name] == exp_type
    finally:
        con.close()


def test_all_five_rules_detect_exact_ground_truth_and_lineage(
    ds_batch_env: dict[str, Path],
) -> None:
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        rows = con.execute(
            """
            SELECT
                flag_id,
                id_contrato,
                rule_id,
                severity,
                risk_points,
                metric_value,
                threshold_value,
                rule_sql_hash,
                dataset_version,
                cutoff_date,
                lineage_hash
            FROM main.gold_red_flags
            """
        ).fetchall()
        assert len(rows) == 30

        by_rule: dict[str, int] = {}
        for row in rows:
            (
                flag_id,
                id_contrato,
                rule_id,
                severity,
                pts,
                m_val,
                t_val,
                sql_hash,
                ds_ver,
                cutoff,
                l_hash,
            ) = row
            by_rule[rule_id] = by_rule.get(rule_id, 0) + 1
            spec = RULE_METADATA[rule_id]
            assert severity == spec.severity
            assert pts == spec.risk_points
            assert isinstance(m_val, Decimal)
            assert isinstance(t_val, Decimal)
            assert sql_hash == compute_rule_sql_hash(rule_id)
            assert len(sql_hash) == 64
            assert len(l_hash) == 64
            assert ds_ver and cutoff and flag_id and id_contrato

        # Expected rule distribution from fixtures/ground_truth_red_flags.json
        assert by_rule == {
            "RF-001": 7,
            "RF-002": 6,
            "RF-003": 6,
            "RF-004": 6,
            "RF-005": 5,
        }

        # Verify UT Salud Digital Caribe contract CO1.PCCNTR.2026.00213 triggered RF-004 via member sanction
        ut_flag = con.execute(
            """
            SELECT rule_id, explanation
            FROM main.gold_red_flags
            WHERE id_contrato = 'CO1.PCCNTR.2026.00213'
            """
        ).fetchone()
        assert ut_flag is not None
        assert ut_flag[0] == "RF-004"
        assert "901523107" in ut_flag[1]
    finally:
        con.close()


def test_entity_risk_scores_tiers_and_exact_decimals(ds_batch_env: dict[str, Path]) -> None:
    assert classify_risk_tier(60) == "CRITICAL"
    assert classify_risk_tier(59) == "HIGH"
    assert classify_risk_tier(35) == "HIGH"
    assert classify_risk_tier(34) == "MEDIUM"
    assert classify_risk_tier(15) == "MEDIUM"
    assert classify_risk_tier(14) == "LOW"
    assert classify_risk_tier(0) == "LOW"

    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        rows = con.execute(
            """
            SELECT entity_id, total_flags, risk_score, risk_tier, valor_en_riesgo_cop
            FROM main.gold_entity_risk_scores
            """
        ).fetchall()
        assert len(rows) > 0
        for _eid, total_flags, score, tier, val_risk in rows:
            assert tier == classify_risk_tier(score)
            assert isinstance(val_risk, Decimal)
            if total_flags == 0:
                assert val_risk == Decimal("0.00")
            else:
                assert val_risk > Decimal("0.00")

        # Infraestructura Express del Caribe (2 RF-004 flags = 100 pts -> CRITICAL)
        express = con.execute(
            """
            SELECT risk_score, risk_tier, valor_en_riesgo_cop
            FROM main.gold_entity_risk_scores
            WHERE entity_id = 'ENT-901412996'
            """
        ).fetchone()
        assert express is not None
        assert express[0] == 100
        assert express[1] == "CRITICAL"
        assert express[2] == Decimal("800000000.00")
    finally:
        con.close()


def test_validate_red_flags_cli_and_sensitivity_pass(ds_batch_env: dict[str, Path]) -> None:
    report = validate_red_flags(
        db_path=ds_batch_env["db_path"],
        fixtures_dir=ds_batch_env["fixtures_dir"],
    )
    assert report["passed"] is True
    assert report["overall"]["precision"] >= 0.80
    assert report["overall"]["recall"] >= 0.85
    assert report["overall"]["fpr"] <= 0.15
    assert report["lineage_completeness"] == 1.0
    for pert in ("minus_10_pct", "base", "plus_10_pct"):
        assert report["sensitivity"][pert]["fpr"] <= 0.15

    exit_code = validate_flags_main(
        [
            "--db-path",
            str(ds_batch_env["db_path"]),
            "--fixtures-dir",
            str(ds_batch_env["fixtures_dir"]),
        ]
    )
    assert exit_code == 0
