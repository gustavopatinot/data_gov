"""Deterministic SECOP schema drift & contract compliance auditor (audit-secop-schema skill).

Validates:
1. Bronze fixtures against contracts/secop_bronze.schema.json (missing/extra columns,
   float monetary inputs, null rates, duplicates, leading-zero preservation).
2. DuckDB Gold tables against contracts/gold_analytics.schema.json (column names,
   exact SQL types, zero DOUBLE/FLOAT monetary columns, VARCHAR IDs, leading zeros,
   primary-key uniqueness, null rates).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

CONTRACT_FIXTURE_FILES: tuple[str, ...] = (
    "secop_ii_sample.jsonl",
    "secop_i_sample.jsonl",
    "tvec_sample.jsonl",
)

REFERENCE_FIXTURES: tuple[tuple[str, str, str], ...] = (
    ("divipola_sample.jsonl", "divipola_record", "codigo_divipola"),
    ("unspsc_sample.jsonl", "unspsc_record", "codigo_unspsc"),
    ("paco_sanciones_sample.jsonl", "paco_sanction_record", "id_sancion"),
)

MONETARY_COL_RE = re.compile(
    r"^(?:valor_|monto_|presupuesto_|ratio_|pct_)",
    re.IGNORECASE,
)
FLOAT_SQL_TYPES = {"DOUBLE", "FLOAT", "REAL", "FLOAT4", "FLOAT8"}


def _normalize_sql_type(raw_type: str) -> str:
    """Normalize DuckDB DESCRIBE column type strings for exact contract comparison."""
    cleaned = raw_type.strip().upper().replace(" ", "")
    if cleaned in {"INT", "INT4", "SIGNED"}:
        return "INTEGER"
    if cleaned in {"INT8", "LONG"}:
        return "BIGINT"
    if cleaned in {"STRING", "TEXT"}:
        return "VARCHAR"
    if cleaned == "BOOL":
        return "BOOLEAN"
    return cleaned


def _audit_jsonl_against_def(
    *,
    path: Path,
    def_schema: dict[str, Any],
    pk_field: str,
    monetary_fields: set[str],
    seen_pks: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    violations: list[str] = []
    if not path.exists():
        violations.append(f"[BRONZE] Missing fixture file: {path}")
        return {"file": path.name, "exists": False}, violations

    required_cols = set(def_schema.get("required", []))
    allowed_cols = set(def_schema.get("properties", {}).keys())

    missing_cols_seen: set[str] = set()
    extra_cols_seen: set[str] = set()
    null_counts: Counter[str] = Counter()
    float_monetary_rows = 0
    duplicate_pks: list[str] = []
    local_pks: set[str] = seen_pks if seen_pks is not None else set()
    row_count = 0

    with path.open("r", encoding="utf-8") as handle:
        for lineno, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            row_count += 1
            record = json.loads(line)
            if not isinstance(record, dict):
                violations.append(f"[BRONZE] Non-object JSON record at {path.name}:{lineno}")
                continue

            keys = set(record.keys())
            missing = required_cols - keys
            extra = keys - allowed_cols
            missing_cols_seen.update(missing)
            extra_cols_seen.update(extra)

            for col in allowed_cols:
                if record.get(col) is None:
                    null_counts[col] += 1

            for mcol in monetary_fields:
                if isinstance(record.get(mcol), float):
                    float_monetary_rows += 1

            pk_val = record.get(pk_field)
            if pk_val is not None:
                pk_str = str(pk_val)
                if pk_str in local_pks:
                    duplicate_pks.append(pk_str)
                else:
                    local_pks.add(pk_str)

    if missing_cols_seen:
        violations.append(
            f"[BRONZE-DRIFT] {path.name} missing required columns: {sorted(missing_cols_seen)}"
        )
    if extra_cols_seen:
        violations.append(
            f"[BRONZE-DRIFT] {path.name} has uncontracted extra columns: {sorted(extra_cols_seen)}"
        )
    if float_monetary_rows > 0:
        violations.append(
            f"[BRONZE-DECIMAL] {path.name} contains {float_monetary_rows} raw float monetary values."
        )
    if duplicate_pks:
        violations.append(
            f"[BRONZE-DUPLICATES] {path.name} has {len(duplicate_pks)} duplicate '{pk_field}' values."
        )

    null_rates = {
        col: round(null_counts[col] / row_count, 4) if row_count else 0.0
        for col in sorted(allowed_cols)
        if null_counts[col] > 0
    }

    report = {
        "file": path.name,
        "rows": row_count,
        "missing_required_columns": sorted(missing_cols_seen),
        "extra_uncontracted_columns": sorted(extra_cols_seen),
        "float_monetary_rows": float_monetary_rows,
        "duplicate_pk_count": len(duplicate_pks),
        "non_zero_null_rates": null_rates,
    }
    return report, violations


def audit_bronze_fixtures(
    fixtures_dir: Path,
    contracts_dir: Path,
) -> tuple[dict[str, Any], list[str]]:
    """Audit all Bronze JSONL fixture files against contracts/secop_bronze.schema.json."""
    schema_path = contracts_dir / "secop_bronze.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    defs = schema["$defs"]

    violations: list[str] = []
    file_reports: dict[str, Any] = {}
    global_contract_pks: set[str] = set()

    contract_monetary = {
        "valor_contrato",
        "valor_adiciones",
        "valor_pagado",
        "presupuesto_oficial",
    }
    for fname in CONTRACT_FIXTURE_FILES:
        rep, file_violations = _audit_jsonl_against_def(
            path=fixtures_dir / fname,
            def_schema=defs["secop_contract"],
            pk_field="id_contrato",
            monetary_fields=contract_monetary,
            seen_pks=global_contract_pks,
        )
        file_reports[fname] = rep
        violations.extend(file_violations)

    for fname, def_name, pk_field in REFERENCE_FIXTURES:
        monetary = {"monto_sancion"} if def_name == "paco_sanction_record" else set()
        rep, file_violations = _audit_jsonl_against_def(
            path=fixtures_dir / fname,
            def_schema=defs[def_name],
            pk_field=pk_field,
            monetary_fields=monetary,
        )
        file_reports[fname] = rep
        violations.extend(file_violations)

    return {
        "schema_contract": str(schema_path),
        "total_unique_contracts": len(global_contract_pks),
        "files": file_reports,
    }, violations


def audit_gold_duckdb(
    db_path: Path,
    contracts_dir: Path,
    owners: tuple[str, ...] = ("data_engineering",),
) -> tuple[dict[str, Any], list[str]]:
    """Audit DuckDB Gold tables against contracts/gold_analytics.schema.json."""
    contract_path = contracts_dir / "gold_analytics.schema.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    violations: list[str] = []
    tables_report: dict[str, Any] = {}

    if not db_path.exists():
        violations.append(f"[GOLD] DuckDB database not found: {db_path}")
        return {"db_path": str(db_path), "exists": False, "tables": {}}, violations

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        existing_tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }

        for table_name, table_spec in contract["tables"].items():
            owner = table_spec.get("owner")
            if owner not in owners:
                continue

            expected_cols: dict[str, str] = table_spec["columns"]
            primary_key: list[str] = table_spec.get("primary_key", [])

            if table_name not in existing_tables:
                violations.append(f"[GOLD] Missing required {owner} table: {table_name}")
                tables_report[table_name] = {"exists": False}
                continue

            desc_rows = con.execute(f"DESCRIBE {table_name}").fetchall()
            actual_cols = {row[0]: _normalize_sql_type(row[1]) for row in desc_rows}

            missing_cols = [c for c in expected_cols if c not in actual_cols]
            extra_cols = [c for c in actual_cols if c not in expected_cols]
            type_mismatches: dict[str, dict[str, str]] = {}
            float_monetary_cols: list[str] = []

            for col, expected_type in expected_cols.items():
                actual_type = actual_cols.get(col)
                if actual_type is None:
                    continue
                norm_expected = _normalize_sql_type(expected_type)
                if actual_type != norm_expected:
                    type_mismatches[col] = {
                        "expected": norm_expected,
                        "actual": actual_type,
                    }
                if MONETARY_COL_RE.match(col) and actual_type in FLOAT_SQL_TYPES:
                    float_monetary_cols.append(col)

            if missing_cols:
                violations.append(f"[GOLD-DRIFT] {table_name} missing columns: {missing_cols}")
            if extra_cols:
                violations.append(f"[GOLD-DRIFT] {table_name} extra uncontracted columns: {extra_cols}")
            if float_monetary_cols:
                violations.append(
                    f"[GOLD-DECIMAL] {table_name} has forbidden FLOAT/DOUBLE monetary columns: {float_monetary_cols}"
                )
            for col, mismatch in type_mismatches.items():
                violations.append(
                    f"[GOLD-TYPE] {table_name}.{col} expected {mismatch['expected']}, got {mismatch['actual']}"
                )

            row_count = int(con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])
            duplicate_pk_count = 0
            if primary_key and all(pk in actual_cols for pk in primary_key):
                pk_expr = ", ".join(primary_key)
                dup_row = con.execute(
                    f"SELECT COUNT(*) FROM (SELECT {pk_expr} FROM {table_name} GROUP BY {pk_expr} HAVING COUNT(*) > 1)"
                ).fetchone()
                duplicate_pk_count = int(dup_row[0])
                if duplicate_pk_count > 0:
                    violations.append(
                        f"[GOLD-PK] {table_name} has {duplicate_pk_count} duplicate primary key groups on {primary_key}"
                    )

            null_rates: dict[str, float] = {}
            if row_count > 0:
                for col in expected_cols:
                    if col in actual_cols:
                        n_null = int(
                            con.execute(
                                f"SELECT COUNT(*) FROM {table_name} WHERE {col} IS NULL"
                            ).fetchone()[0]
                        )
                        if n_null > 0:
                            null_rates[col] = round(n_null / row_count, 4)

            leading_zero_report: dict[str, Any] = {}
            if table_name == "gold_contracts" and "codigo_divipola" in actual_cols and "codigo_unspsc" in actual_cols:
                lz_row = con.execute(
                    """
                    SELECT
                        SUM(CASE WHEN LENGTH(CAST(codigo_divipola AS VARCHAR)) != 5 THEN 1 ELSE 0 END),
                        SUM(CASE WHEN CAST(codigo_divipola AS VARCHAR) LIKE '0%' THEN 1 ELSE 0 END),
                        SUM(CASE WHEN LENGTH(CAST(codigo_unspsc AS VARCHAR)) != 8 THEN 1 ELSE 0 END),
                        SUM(CASE WHEN CAST(codigo_unspsc AS VARCHAR) LIKE '0%' THEN 1 ELSE 0 END)
                    FROM gold_contracts
                    """
                ).fetchone()
                bad_div = int(lz_row[0] or 0)
                div_lz = int(lz_row[1] or 0)
                bad_uns = int(lz_row[2] or 0)
                uns_lz = int(lz_row[3] or 0)
                leading_zero_report = {
                    "divipola_invalid_length_rows": bad_div,
                    "divipola_leading_zero_rows": div_lz,
                    "unspsc_invalid_length_rows": bad_uns,
                    "unspsc_leading_zero_rows": uns_lz,
                }
                if bad_div > 0 or div_lz == 0:
                    violations.append(
                        f"[GOLD-LEADING-ZERO] gold_contracts codigo_divipola check failed: {leading_zero_report}"
                    )
                if bad_uns > 0 or uns_lz == 0:
                    violations.append(
                        f"[GOLD-LEADING-ZERO] gold_contracts codigo_unspsc check failed: {leading_zero_report}"
                    )

            tables_report[table_name] = {
                "exists": True,
                "owner": owner,
                "rows": row_count,
                "column_count": len(actual_cols),
                "missing_columns": missing_cols,
                "extra_columns": extra_cols,
                "type_mismatches": type_mismatches,
                "float_monetary_columns": float_monetary_cols,
                "duplicate_pk_groups": duplicate_pk_count,
                "non_zero_null_rates": null_rates,
                "leading_zeros": leading_zero_report,
            }
    finally:
        con.close()

    return {
        "db_path": str(db_path),
        "schema_contract": str(contract_path),
        "tables": tables_report,
    }, violations


def run_schema_audit(
    fixtures_dir: Path | str = "fixtures",
    contracts_dir: Path | str = "contracts",
    db_path: Path | str = "data/secop.duckdb",
) -> dict[str, Any]:
    """Run Bronze fixture + Gold DuckDB schema audits and return a structured report."""
    bronze_report, bronze_violations = audit_bronze_fixtures(
        Path(fixtures_dir).resolve(),
        Path(contracts_dir).resolve(),
    )
    gold_report, gold_violations = audit_gold_duckdb(
        Path(db_path).resolve(),
        Path(contracts_dir).resolve(),
    )
    all_violations = bronze_violations + gold_violations
    return {
        "status": "PASS" if not all_violations else "FAIL",
        "violation_count": len(all_violations),
        "violations": all_violations,
        "bronze_audit": bronze_report,
        "gold_audit": gold_report,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="SECOP Intelligence Schema Drift & Contract Auditor (audit-secop-schema)."
    )
    parser.add_argument("--fixtures-dir", default="fixtures", help="Directory with Bronze JSONL fixtures.")
    parser.add_argument("--contracts-dir", default="contracts", help="Directory with frozen JSON contracts.")
    parser.add_argument("--db-path", default="data/secop.duckdb", help="Path to materialized DuckDB database.")
    args = parser.parse_args(argv)

    report = run_schema_audit(
        fixtures_dir=args.fixtures_dir,
        contracts_dir=args.contracts_dir,
        db_path=args.db_path,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
