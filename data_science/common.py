"""Shared utilities for exact Decimal math, deterministic hashing, and DuckDB I/O."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

CENT = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
ZERO_COP = Decimal("0.00")

# Exact PyArrow schemas aligned 1:1 with contracts/gold_analytics.schema.json
GOLD_ARROW_SCHEMAS: dict[str, pa.Schema] = {
    "gold_resolved_entities": pa.schema(
        [
            pa.field("entity_id", pa.string(), nullable=False),
            pa.field("nit_canonical", pa.string(), nullable=False),
            pa.field("dv_valido", pa.bool_(), nullable=False),
            pa.field("canonical_name", pa.string(), nullable=False),
            pa.field("entity_type", pa.string(), nullable=False),
            pa.field("aliases_json", pa.string(), nullable=False),
            pa.field("raw_nits_json", pa.string(), nullable=False),
            pa.field("total_contratos", pa.int32(), nullable=False),
            pa.field("valor_total_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("tiene_sancion_paco", pa.bool_(), nullable=False),
            pa.field("cluster_confidence", pa.decimal128(5, 4), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
            pa.field("lineage_hash", pa.string(), nullable=False),
        ]
    ),
    "gold_ut_memberships": pa.schema(
        [
            pa.field("id_contrato", pa.string(), nullable=False),
            pa.field("consortium_entity_id", pa.string(), nullable=False),
            pa.field("consortium_name", pa.string(), nullable=False),
            pa.field("member_entity_id", pa.string(), nullable=False),
            pa.field("member_nit_canonical", pa.string(), nullable=False),
            pa.field("member_name", pa.string(), nullable=False),
            pa.field("porcentaje_participacion", pa.decimal128(6, 2), nullable=False),
            pa.field("valor_participacion_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
        ]
    ),
    "gold_entity_graph_edges": pa.schema(
        [
            pa.field("edge_id", pa.string(), nullable=False),
            pa.field("source_id", pa.string(), nullable=False),
            pa.field("source_label", pa.string(), nullable=False),
            pa.field("source_type", pa.string(), nullable=False),
            pa.field("target_id", pa.string(), nullable=False),
            pa.field("target_label", pa.string(), nullable=False),
            pa.field("target_type", pa.string(), nullable=False),
            pa.field("relation_type", pa.string(), nullable=False),
            pa.field("weight_count", pa.int32(), nullable=False),
            pa.field("total_valor_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("sample_contract_id", pa.string(), nullable=False),
        ]
    ),
    "gold_red_flags": pa.schema(
        [
            pa.field("flag_id", pa.string(), nullable=False),
            pa.field("id_contrato", pa.string(), nullable=False),
            pa.field("entity_id_contratista", pa.string(), nullable=False),
            pa.field("nit_entidad_norm", pa.string(), nullable=False),
            pa.field("rule_id", pa.string(), nullable=False),
            pa.field("rule_name", pa.string(), nullable=False),
            pa.field("legal_basis", pa.string(), nullable=False),
            pa.field("severity", pa.string(), nullable=False),
            pa.field("risk_points", pa.int32(), nullable=False),
            pa.field("metric_value", pa.decimal128(18, 2), nullable=False),
            pa.field("threshold_value", pa.decimal128(18, 2), nullable=False),
            pa.field("explanation", pa.string(), nullable=False),
            pa.field("rule_sql_hash", pa.string(), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
            pa.field("lineage_hash", pa.string(), nullable=False),
        ]
    ),
    "gold_entity_risk_scores": pa.schema(
        [
            pa.field("entity_id", pa.string(), nullable=False),
            pa.field("canonical_name", pa.string(), nullable=False),
            pa.field("entity_type", pa.string(), nullable=False),
            pa.field("total_flags", pa.int32(), nullable=False),
            pa.field("critical_flags", pa.int32(), nullable=False),
            pa.field("high_flags", pa.int32(), nullable=False),
            pa.field("medium_flags", pa.int32(), nullable=False),
            pa.field("risk_score", pa.int32(), nullable=False),
            pa.field("risk_tier", pa.string(), nullable=False),
            pa.field("valor_en_riesgo_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
        ]
    ),
    "gold_market_concentration": pa.schema(
        [
            pa.field("codigo_unspsc", pa.string(), nullable=False),
            pa.field("descripcion_unspsc", pa.string(), nullable=False),
            pa.field("sector", pa.string(), nullable=False),
            pa.field("total_contratos", pa.int32(), nullable=False),
            pa.field("unique_buyers", pa.int32(), nullable=False),
            pa.field("unique_suppliers", pa.int32(), nullable=False),
            pa.field("valor_total_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("hhi_index", pa.decimal128(10, 2), nullable=False),
            pa.field("hhi_tier", pa.string(), nullable=False),
            pa.field("top4_share_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("single_bidder_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("direct_contracting_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("consortium_share_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("avg_good_procurement_score", pa.decimal128(6, 2), nullable=False),
            pa.field("top_supplier_entity_id", pa.string(), nullable=False),
            pa.field("top_supplier_name", pa.string(), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
        ]
    ),
    "gold_procurement_scores": pa.schema(
        [
            pa.field("nit_entidad_norm", pa.string(), nullable=False),
            pa.field("nombre_entidad", pa.string(), nullable=False),
            pa.field("codigo_divipola", pa.string(), nullable=False),
            pa.field("departamento", pa.string(), nullable=False),
            pa.field("municipio", pa.string(), nullable=False),
            pa.field("total_contratos", pa.int32(), nullable=False),
            pa.field("valor_total_cop", pa.decimal128(18, 2), nullable=False),
            pa.field("transparency_score", pa.decimal128(6, 2), nullable=False),
            pa.field("integrity_score", pa.decimal128(6, 2), nullable=False),
            pa.field("good_procurement_score", pa.decimal128(6, 2), nullable=False),
            pa.field("pct_complete_fields", pa.decimal128(6, 2), nullable=False),
            pa.field("pct_valid_dian_dv", pa.decimal128(6, 2), nullable=False),
            pa.field("pct_open_competition", pa.decimal128(6, 2), nullable=False),
            pa.field("pct_multi_bidder", pa.decimal128(6, 2), nullable=False),
            pa.field("rf001_rate_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("rf002_rate_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("rf003_rate_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("rf004_rate_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("rf005_rate_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
        ]
    ),
    "gold_data_quality_metrics": pa.schema(
        [
            pa.field("metric_id", pa.string(), nullable=False),
            pa.field("scope_type", pa.string(), nullable=False),
            pa.field("scope_key", pa.string(), nullable=False),
            pa.field("scope_label", pa.string(), nullable=False),
            pa.field("total_records", pa.int32(), nullable=False),
            pa.field("completeness_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("valid_dian_dv_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("leading_zeros_preserved_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("exact_decimal_pct", pa.decimal128(6, 2), nullable=False),
            pa.field("sentinel_or_null_count", pa.int32(), nullable=False),
            pa.field("quarantine_count", pa.int32(), nullable=False),
            pa.field("overall_quality_score", pa.decimal128(6, 2), nullable=False),
            pa.field("dataset_version", pa.string(), nullable=False),
            pa.field("cutoff_date", pa.date32(), nullable=False),
        ]
    ),
}


def to_decimal(value: Decimal | int | str | None, quant: Decimal = CENT) -> Decimal:
    """Convert exact numeric representation to quantized Decimal without float coercion."""
    if value is None:
        return Decimal("0").quantize(quant, rounding=ROUND_HALF_UP)
    if isinstance(value, Decimal):
        return value.quantize(quant, rounding=ROUND_HALF_UP)
    if isinstance(value, int):
        return Decimal(value).quantize(quant, rounding=ROUND_HALF_UP)
    cleaned = str(value).strip()
    if not cleaned:
        return Decimal("0").quantize(quant, rounding=ROUND_HALF_UP)
    return Decimal(cleaned).quantize(quant, rounding=ROUND_HALF_UP)


def fmt_decimal(value: Decimal | int | str | None) -> str:
    """Serialize monetary amount as exact DECIMAL(18,2) string."""
    return str(to_decimal(value, CENT))


def parse_iso_date(value: date | datetime | str) -> date:
    """Normalize a date or ISO-8601 string to a datetime.date object."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def sha256_hex(*parts: Any) -> str:
    """Compute deterministic 64-char SHA-256 hex digest over pipe-delimited parts."""
    payload = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def strip_accents(text: str) -> str:
    """Remove Spanish diacritics while keeping base ASCII characters."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_text(text: str) -> str:
    """Accent-fold, lowercase, and collapse non-alphanumeric whitespace."""
    folded = strip_accents(text).lower()
    folded = re.sub(r"[^a-z0-9\s]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def find_table_qualified(con: duckdb.DuckDBPyConnection, table_name: str) -> str | None:
    """Locate a table/view across DuckDB schemas, preferring 'main'."""
    rows = con.execute(
        """
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE lower(table_name) = lower(?)
        ORDER BY CASE WHEN table_schema = 'main' THEN 0 ELSE 1 END, table_schema
        """,
        [table_name],
    ).fetchall()
    if not rows:
        return None
    schema_name, tbl_name = rows[0]
    return f'"{schema_name}"."{tbl_name}"'


def get_table_columns(con: duckdb.DuckDBPyConnection, qualified_table: str) -> set[str]:
    """Return lowercase column names of a qualified DuckDB table/view."""
    parts = [p.strip('"') for p in qualified_table.split(".")]
    schema_name, tbl_name = (parts[0], parts[1]) if len(parts) == 2 else ("main", parts[0])
    rows = con.execute(
        """
        SELECT lower(column_name)
        FROM information_schema.columns
        WHERE lower(table_schema) = lower(?) AND lower(table_name) = lower(?)
        """,
        [schema_name, tbl_name],
    ).fetchall()
    return {r[0] for r in rows}


def export_gold_table_to_parquet(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    gold_dir: Path,
) -> Path:
    """Export a DS Gold DuckDB table to Parquet with strict PyArrow DECIMAL schemas."""
    if table_name not in GOLD_ARROW_SCHEMAS:
        raise ValueError(f"Unsupported DS Gold table for export: {table_name}")

    gold_dir.mkdir(parents=True, exist_ok=True)
    target_schema = GOLD_ARROW_SCHEMAS[table_name]
    col_names = [field.name for field in target_schema]
    cols_sql = ", ".join(col_names)

    rows = con.execute(f"SELECT {cols_sql} FROM main.{table_name}").fetchall()
    columns_data: dict[str, list[Any]] = {name: [] for name in col_names}
    for row in rows:
        for idx, field in enumerate(target_schema):
            val = row[idx]
            if pa.types.is_decimal(field.type):
                quant = Decimal("1").scaleb(-field.type.scale)
                val = to_decimal(val, quant)
            elif pa.types.is_date32(field.type):
                val = parse_iso_date(val)
            elif pa.types.is_integer(field.type):
                val = int(val)
            elif pa.types.is_boolean(field.type):
                val = bool(val)
            else:
                val = str(val)
            columns_data[field.name].append(val)

    arrays = [
        pa.array(columns_data[field.name], type=field.type)
        for field in target_schema
    ]
    arrow_table = pa.Table.from_arrays(arrays, schema=target_schema)
    out_path = gold_dir / f"{table_name}.parquet"
    pq.write_table(arrow_table, out_path, compression="snappy")
    return out_path
