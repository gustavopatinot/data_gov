"""End-to-end Data Engineering pipeline CLI: Bronze Parquet -> dbt build/test -> Gold Parquet export."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import duckdb

from data_engineering.ingestion.bronze_writer import BronzeParquetWriter
from data_engineering.ingestion.connectors import LocalFixtureConnector

DBT_PROJECT_DIR = Path(__file__).resolve().parent.parent / "dbt_project"
GOLD_EXPORT_TABLES: tuple[str, ...] = ("gold_contracts", "gold_entity_summary")


def _resolve_dbt_executable() -> str:
    """Locate the dbt binary alongside the active virtualenv Python interpreter or on PATH."""
    candidates = [
        Path(sys.executable).parent / "dbt",
        Path(sys.prefix) / "bin" / "dbt",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    found = shutil.which("dbt")
    if found:
        return found
    raise FileNotFoundError(
        f"Could not find 'dbt' executable next to {sys.executable} or on PATH."
    )


def _run_dbt_build(
    *,
    dbt_project_dir: Path,
    db_path: Path,
    bronze_dir: Path,
    target_path: Path,
    log_path: Path,
    target: str = "dev",
) -> dict[str, Any]:
    """Execute `dbt build` (models + tests) against DuckDB with deterministic env vars."""
    dbt_bin = _resolve_dbt_executable()
    target_path.mkdir(parents=True, exist_ok=True)
    log_path.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["DBT_PROFILES_DIR"] = str(dbt_project_dir.resolve())
    env["SECOP_DB_PATH"] = str(db_path.resolve())
    env["SECOP_BRONZE_DIR"] = str(bronze_dir.resolve())

    cmd = [
        dbt_bin,
        "build",
        "--project-dir",
        str(dbt_project_dir.resolve()),
        "--profiles-dir",
        str(dbt_project_dir.resolve()),
        "--target",
        target,
        "--target-path",
        str(target_path.resolve()),
        "--log-path",
        str(log_path.resolve()),
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(dbt_project_dir.resolve()),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"dbt build failed with exit code {proc.returncode}.\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )

    run_results_path = target_path / "run_results.json"
    summary: dict[str, Any] = {
        "returncode": proc.returncode,
        "models_passed": 0,
        "tests_passed": 0,
        "total_nodes": 0,
    }
    if run_results_path.exists():
        payload = json.loads(run_results_path.read_text(encoding="utf-8"))
        results = payload.get("results", [])
        summary["total_nodes"] = len(results)
        for item in results:
            uid = str(item.get("unique_id", ""))
            status = str(item.get("status", ""))
            if uid.startswith("model.") and status == "success":
                summary["models_passed"] += 1
            elif uid.startswith("test.") and status == "pass":
                summary["tests_passed"] += 1
    return summary


def _export_gold_parquet(db_path: Path, gold_dir: Path) -> dict[str, dict[str, Any]]:
    """Zero-copy export of Gold tables from DuckDB to Snappy Parquet files."""
    gold_dir.mkdir(parents=True, exist_ok=True)
    exports: dict[str, dict[str, Any]] = {}
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        for table_name in GOLD_EXPORT_TABLES:
            out_path = (gold_dir / f"{table_name}.parquet").resolve()
            escaped_path = str(out_path).replace("'", "''")
            con.execute(
                f"COPY (SELECT * FROM {table_name}) TO '{escaped_path}' "
                "(FORMAT PARQUET, COMPRESSION SNAPPY)"
            )
            row_count = int(con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])
            exports[table_name] = {"path": str(out_path), "rows": row_count}
    finally:
        con.close()
    return exports


def _collect_lineage_summary(db_path: Path) -> dict[str, Any]:
    """Read table row counts and lineage metadata from the materialized DuckDB warehouse."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        tables = (
            "stg_ut_members",
            "silver_ocds_contracts",
            "gold_contracts",
            "gold_entity_summary",
        )
        counts = {
            tbl: int(con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]) for tbl in tables
        }
        meta = con.execute(
            """
            SELECT
                MAX(dataset_version) AS dataset_version,
                CAST(MAX(cutoff_date) AS VARCHAR) AS cutoff_date,
                COUNT(DISTINCT lineage_hash) AS unique_lineage_hashes,
                SUM(CASE WHEN tiene_sancion_paco THEN 1 ELSE 0 END) AS paco_flagged_contracts,
                CAST(SUM(valor_total) AS VARCHAR) AS total_valor_cop
            FROM gold_contracts
            """
        ).fetchone()
        return {
            "table_row_counts": counts,
            "dataset_version": meta[0],
            "cutoff_date": meta[1],
            "unique_lineage_hashes": int(meta[2]),
            "paco_flagged_contracts": int(meta[3]),
            "total_valor_cop": meta[4],
        }
    finally:
        con.close()


def run_de_pipeline(
    fixtures_dir: Path | str = "fixtures",
    data_dir: Path | str = "data",
    db_path: Path | str | None = None,
    dbt_project_dir: Path | str = DBT_PROJECT_DIR,
    target: str = "dev",
) -> dict[str, Any]:
    """Run the complete Bronze -> Silver OCDS -> Gold DE pipeline and return a JSON-serializable report."""
    fixtures_path = Path(fixtures_dir).resolve()
    data_path = Path(data_dir).resolve()
    bronze_dir = data_path / "bronze"
    gold_dir = data_path / "gold"
    resolved_db = Path(db_path).resolve() if db_path is not None else (data_path / "secop.duckdb")
    resolved_db.parent.mkdir(parents=True, exist_ok=True)

    # 1. Ingest & validate fixtures into typed Bronze Parquet files
    connector = LocalFixtureConnector(fixtures_path)
    batch = connector.load_all()
    writer = BronzeParquetWriter(bronze_dir)
    bronze_reports = writer.write_batch(batch)

    # 2. Execute dbt build (staging -> silver -> gold + schema & singular tests)
    dbt_summary = _run_dbt_build(
        dbt_project_dir=Path(dbt_project_dir),
        db_path=resolved_db,
        bronze_dir=bronze_dir,
        target_path=data_path / "dbt_target",
        log_path=data_path / "dbt_logs",
        target=target,
    )

    # 3. Export Gold tables to Parquet
    gold_exports = _export_gold_parquet(resolved_db, gold_dir)

    # 4. Collect lineage & row-count summary
    warehouse_summary = _collect_lineage_summary(resolved_db)

    return {
        "status": "SUCCESS",
        "ingested_at_utc": batch.ingested_at_utc,
        "db_path": str(resolved_db),
        "bronze": {
            name: {"path": rep.path, "rows": rep.rows} for name, rep in bronze_reports.items()
        },
        "dbt": dbt_summary,
        "gold_exports": gold_exports,
        "warehouse": warehouse_summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="SECOP Intelligence Data Engineering pipeline (Bronze -> dbt -> Gold)."
    )
    parser.add_argument("--fixtures-dir", default="fixtures", help="Directory containing JSONL fixtures.")
    parser.add_argument("--data-dir", default="data", help="Output directory for bronze/, gold/, and DuckDB.")
    parser.add_argument("--db-path", default=None, help="Optional explicit DuckDB file path.")
    parser.add_argument("--target", default="dev", help="dbt target name (default: dev).")
    args = parser.parse_args(argv)

    report = run_de_pipeline(
        fixtures_dir=args.fixtures_dir,
        data_dir=args.data_dir,
        db_path=args.db_path,
        target=args.target,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
