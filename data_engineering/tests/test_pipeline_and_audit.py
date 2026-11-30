"""End-to-end integration tests for DE pipeline, dbt models/tests, Gold contract fidelity, and audit_schema."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from data_engineering.orchestration.audit_schema import (
    audit_bronze_fixtures,
    audit_gold_duckdb,
    run_schema_audit,
)
from data_engineering.orchestration.audit_schema import (
    main as audit_main,
)
from data_engineering.orchestration.dagster_defs import (
    check_asset_freshness,
    topological_asset_order,
)
from data_engineering.orchestration.pipeline import run_de_pipeline

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
CONTRACTS_DIR = REPO_ROOT / "contracts"


def test_full_pipeline_dbt_gold_contracts_and_freshness(tmp_path: Path) -> None:
    report = run_de_pipeline(fixtures_dir=FIXTURES_DIR, data_dir=tmp_path)

    assert report["status"] == "SUCCESS"
    assert report["dbt"]["returncode"] == 0
    assert report["dbt"]["models_passed"] == 8
    assert report["dbt"]["tests_passed"] >= 40
    assert report["warehouse"]["table_row_counts"]["gold_contracts"] == 220
    assert report["warehouse"]["table_row_counts"]["gold_entity_summary"] == 10
    assert report["warehouse"]["table_row_counts"]["stg_ut_members"] > 0
    assert report["warehouse"]["paco_flagged_contracts"] > 0

    # Verify Gold Parquet exports exist and match row counts
    gold_contracts_pq = tmp_path / "gold" / "gold_contracts.parquet"
    gold_summary_pq = tmp_path / "gold" / "gold_entity_summary.parquet"
    assert gold_contracts_pq.exists()
    assert gold_summary_pq.exists()
    assert pq.read_table(gold_contracts_pq).num_rows == 220
    assert pq.read_table(gold_summary_pq).num_rows == 10

    # Verify exact column-for-column & type-for-type match with contracts/gold_analytics.schema.json
    gold_contract = json.loads((CONTRACTS_DIR / "gold_analytics.schema.json").read_text(encoding="utf-8"))
    db_path = tmp_path / "secop.duckdb"
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        for table_name in ("gold_contracts", "gold_entity_summary"):
            expected_cols = gold_contract["tables"][table_name]["columns"]
            desc = con.execute(f"DESCRIBE {table_name}").fetchall()
            actual_cols = {row[0]: row[1].upper().replace(" ", "") for row in desc}
            assert list(actual_cols.keys()) == list(expected_cols.keys())
            assert actual_cols == {k: v.upper().replace(" ", "") for k, v in expected_cols.items()}

        # Verify stg_ut_members is materialized as a BASE TABLE for Data Science
        tbl_type = con.execute(
            "SELECT table_type FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name = 'stg_ut_members'"
        ).fetchone()
        assert tbl_type is not None
        assert tbl_type[0] == "BASE TABLE"
    finally:
        con.close()

    # Verify audit_schema passes cleanly
    audit_report = run_schema_audit(
        fixtures_dir=FIXTURES_DIR,
        contracts_dir=CONTRACTS_DIR,
        db_path=db_path,
    )
    assert audit_report["status"] == "PASS"
    assert audit_report["violation_count"] == 0
    assert (
        audit_main(
            [
                "--fixtures-dir",
                str(FIXTURES_DIR),
                "--contracts-dir",
                str(CONTRACTS_DIR),
                "--db-path",
                str(db_path),
            ]
        )
        == 0
    )

    # Verify asset graph ordering and freshness SLA check
    order = topological_asset_order()
    assert order.index("bronze_secop_contracts") < order.index("silver_ocds_contracts")
    assert order.index("silver_ocds_contracts") < order.index("gold_contracts")
    assert order.index("gold_contracts") < order.index("gold_entity_summary")

    freshness = check_asset_freshness(tmp_path)
    assert freshness.all_fresh is True


def test_audit_schema_detects_injected_float_and_drift_violations(tmp_path: Path) -> None:
    # Build a valid DB first
    run_de_pipeline(fixtures_dir=FIXTURES_DIR, data_dir=tmp_path)
    db_path = tmp_path / "secop.duckdb"

    # Inject a forbidden DOUBLE monetary column and an extra drift column into gold_contracts
    corrupted_db = tmp_path / "corrupted.duckdb"
    shutil.copy2(db_path, corrupted_db)
    con = duckdb.connect(str(corrupted_db))
    try:
        con.execute(
            """
            CREATE OR REPLACE TABLE gold_contracts AS
            SELECT
                * EXCLUDE (valor_contrato),
                CAST(valor_contrato AS DOUBLE) AS valor_contrato,
                'unexpected_drift' AS extra_drift_col
            FROM gold_contracts
            """
        )
    finally:
        con.close()

    gold_report, violations = audit_gold_duckdb(corrupted_db, CONTRACTS_DIR)
    assert any("[GOLD-DECIMAL]" in v and "valor_contrato" in v for v in violations)
    assert any("[GOLD-DRIFT]" in v and "extra_drift_col" in v for v in violations)
    assert "valor_contrato" in gold_report["tables"]["gold_contracts"]["float_monetary_columns"]

    # Inject Bronze schema drift + float monetary value into a temporary fixtures copy
    bad_fixtures = tmp_path / "bad_fixtures"
    shutil.copytree(FIXTURES_DIR, bad_fixtures)
    secop_ii_path = bad_fixtures / "secop_ii_sample.jsonl"
    lines = secop_ii_path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["valor_contrato"] = 123456.78
    first["uncontracted_extra_field"] = "drift"
    first.pop("codigo_unspsc")
    lines[0] = json.dumps(first)
    secop_ii_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    _, bronze_violations = audit_bronze_fixtures(bad_fixtures, CONTRACTS_DIR)
    assert any("[BRONZE-DRIFT]" in v and "codigo_unspsc" in v for v in bronze_violations)
    assert any("[BRONZE-DRIFT]" in v and "uncontracted_extra_field" in v for v in bronze_violations)
    assert any("[BRONZE-DECIMAL]" in v for v in bronze_violations)

    # CLI must exit with code 1 when violations exist
    exit_code = audit_main(
        [
            "--fixtures-dir",
            str(bad_fixtures),
            "--contracts-dir",
            str(CONTRACTS_DIR),
            "--db-path",
            str(corrupted_db),
        ]
    )
    assert exit_code == 1
