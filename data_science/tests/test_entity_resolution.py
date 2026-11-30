"""Tests for Colombian NIT utils, Entity Resolution, UT disaggregation, and Graph tables."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from data_science.entity_resolution.nit_utils import (
    compute_dian_dv,
    make_entity_id,
    normalize_entity_name,
    normalize_nit,
    validate_dian_dv,
)
from data_science.evals.eval_entity_resolution import evaluate_entity_resolution


def test_nit_normalization_and_dian_dv() -> None:
    base = "900412881"
    dv = compute_dian_dv(base)
    assert len(dv) == 1 and dv.isdigit()

    # All variants normalize to canonical 9-digit string
    assert normalize_nit(f"{base}-{dv}") == base
    assert normalize_nit(f"900.412.881-{dv}") == base
    assert normalize_nit(f"00{base}") == base
    assert normalize_nit(f"  {base} ") == base

    # Check digit validation accepts valid DVs and rejects corrupted/missing DVs
    assert validate_dian_dv(f"{base}-{dv}") is True
    assert validate_dian_dv(f"900.412.881-{dv}") is True
    wrong_dv = str((int(dv) + 1) % 10)
    assert validate_dian_dv(f"{base}-{wrong_dv}") is False
    assert validate_dian_dv(base) is False
    assert validate_dian_dv(base, dv=dv) is True

    # Deterministic entity_id prefixes
    assert make_entity_id(f"900.412.881-{dv}", "SUPPLIER") == "ENT-900412881"
    assert make_entity_id(f"901.700.222-{compute_dian_dv('901700222')}", "CONSORTIUM_UT") == "ENT-901700222"
    assert make_entity_id("890905211-1", "BUYER") == "BUY-890905211"

    # Legal name normalization aligns SAS / S.A.S. / S A S variants
    assert normalize_entity_name("CONSTRUCTORA ANDINA S.A.S.") == "CONSTRUCTORA ANDINA SAS"
    assert normalize_entity_name("Constructora Andina SAS") == "CONSTRUCTORA ANDINA SAS"
    assert normalize_entity_name("CONSTRUCTORA ANDINA S A S") == "CONSTRUCTORA ANDINA SAS"

    with pytest.raises(ValueError):
        normalize_nit("")


def test_er_gold_tables_match_contract_schema(ds_batch_env: dict[str, Path]) -> None:
    contract = json.loads(
        (ds_batch_env["contracts_dir"] / "gold_analytics.schema.json").read_text(encoding="utf-8")
    )
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        for table_name in (
            "gold_resolved_entities",
            "gold_ut_memberships",
            "gold_entity_graph_edges",
        ):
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
            assert list(actual_cols.keys()) == list(expected_cols.keys()), (
                f"Column mismatch in {table_name}: {actual_cols} vs {expected_cols}"
            )
            for col_name, exp_type in expected_cols.items():
                assert actual_cols[col_name] == exp_type, (
                    f"Type mismatch in {table_name}.{col_name}: {actual_cols[col_name]} != {exp_type}"
                )
    finally:
        con.close()


def test_alias_clustering_ut_disaggregation_and_paco_propagation(
    ds_batch_env: dict[str, Path],
) -> None:
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        # 1. Alias clustering for CONSTRUCTORA ANDINA S.A.S.
        row = con.execute(
            """
            SELECT canonical_name, aliases_json, dv_valido, valor_total_cop, cluster_confidence
            FROM main.gold_resolved_entities
            WHERE entity_id = 'ENT-900412881'
            """
        ).fetchone()
        assert row is not None
        canonical_name, aliases_json, dv_valido, valor_total_cop, conf = row
        assert canonical_name == "CONSTRUCTORA ANDINA S.A.S."
        aliases = set(json.loads(aliases_json))
        assert {
            "CONSTRUCTORA ANDINA S.A.S.",
            "Constructora Andina SAS",
            "CONSTRUCTORA ANDINA S A S",
        }.issubset(aliases)
        assert dv_valido is True
        assert isinstance(valor_total_cop, Decimal)
        assert conf >= Decimal("0.8500")

        # 2. PACO sanction propagation to UT SALUD DIGITAL CARIBE (contains sanctioned 901523107)
        ut_row = con.execute(
            """
            SELECT entity_type, canonical_name, tiene_sancion_paco
            FROM main.gold_resolved_entities
            WHERE entity_id = 'ENT-901700222'
            """
        ).fetchone()
        assert ut_row is not None
        assert ut_row[0] == "CONSORTIUM_UT"
        assert ut_row[1] == "UT SALUD DIGITAL CARIBE"
        assert ut_row[2] is True

        # 3. Clean consortium Consorcio Vial Antioquia 2025 must NOT be flagged as sanctioned
        clean_ut = con.execute(
            "SELECT tiene_sancion_paco FROM main.gold_resolved_entities WHERE entity_id = 'ENT-901700111'"
        ).fetchone()
        assert clean_ut is not None and clean_ut[0] is False

        # 4. Exact Decimal UT participation values sum to contract valor_total
        ut_check = con.execute(
            """
            SELECT
                u.id_contrato,
                SUM(u.porcentaje_participacion) AS sum_pct,
                SUM(u.valor_participacion_cop) AS sum_val,
                c.valor_total
            FROM main.gold_ut_memberships u
            JOIN gold_contracts c ON u.id_contrato = c.id_contrato
            GROUP BY u.id_contrato, c.valor_total
            """
        ).fetchall()
        assert len(ut_check) > 0
        for cid, sum_pct, sum_val, c_total in ut_check:
            assert sum_pct == Decimal("100.00"), f"UT pct sum != 100.00 for {cid}"
            assert sum_val == c_total, f"UT Decimal value mismatch for {cid}: {sum_val} != {c_total}"

        # 5. Entity graph contains both CONTRACTED_WITH and MEMBER_OF edges
        rel_counts = dict(
            con.execute(
                "SELECT relation_type, COUNT(*) FROM main.gold_entity_graph_edges GROUP BY 1"
            ).fetchall()
        )
        assert rel_counts.get("CONTRACTED_WITH", 0) > 0
        assert rel_counts.get("MEMBER_OF", 0) == 9  # 2 + 3 + 2 + 2 unique consortium-member links
    finally:
        con.close()


def test_entity_resolution_eval_suite_achieves_perfect_f1(ds_batch_env: dict[str, Path]) -> None:
    report = evaluate_entity_resolution(
        db_path=ds_batch_env["db_path"],
        fixtures_dir=ds_batch_env["fixtures_dir"],
    )
    assert report["passed"] is True
    assert report["supplier_resolution"]["f1"] == 1.0
    assert report["supplier_resolution"]["precision"] == 1.0
    assert report["supplier_resolution"]["recall"] == 1.0
    assert report["ut_disaggregation"]["accuracy"] == 1.0
    assert report["ut_disaggregation"]["decimal_sum_exact"] is True
    assert report["ut_disaggregation"]["paco_sanction_propagation_verified"] is True
