"""PPDS Data Quality Business Rules monitor for SECOP Intelligence.

Materializes `main.gold_data_quality_metrics` matching contracts/gold_analytics.schema.json:
- 1 row for scope_type='GLOBAL' (metric_id='GLOBAL:ALL')
- 1 row per source_dataset for scope_type='SOURCE'
- 1 row per buyer nit_entidad_norm for scope_type='BUYER'
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import duckdb

from data_science.common import (
    CENT,
    ZERO_COP,
    find_table_qualified,
    get_table_columns,
    normalize_text,
    parse_iso_date,
    to_decimal,
)
from data_science.entity_resolution.nit_utils import make_entity_id, validate_dian_dv

HUNDRED = Decimal("100.00")

SENTINEL_STRINGS: frozenset[str] = frozenset(
    {
        "",
        "no definido",
        "n a",
        "na",
        "sin descripcion",
        "sin informacion",
        "null",
        "none",
        "nd",
        "s n",
    }
)

SOURCE_LABELS: dict[str, str] = {
    "secop_ii": "SECOP II",
    "secop_i": "SECOP I",
    "tvec": "Tienda Virtual del Estado Colombiano (TVEC)",
}

MONETARY_COLUMNS: tuple[str, ...] = (
    "valor_contrato",
    "valor_adiciones",
    "valor_total",
    "valor_pagado",
    "presupuesto_oficial",
)

# Weights for overall_quality_score (sum = 1.00)
W_COMPLETENESS = Decimal("0.30")
W_DIAN_DV = Decimal("0.25")
W_LEADING_ZEROS = Decimal("0.25")
W_EXACT_DECIMAL = Decimal("0.20")


def _clamp_pct(value: Decimal) -> Decimal:
    """Clamp an exact Decimal percentage to [0.00, 100.00]."""
    return min(HUNDRED, max(ZERO_COP, value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _pct(numerator: int | Decimal, denominator: int | Decimal) -> Decimal:
    """Compute exact Decimal percentage in [0.00, 100.00]."""
    den = Decimal(denominator)
    if den <= Decimal("0"):
        return ZERO_COP
    return _clamp_pct((Decimal(numerator) * Decimal("100")) / den)


def _is_sentinel_or_null(value: Any) -> bool:
    """Return True if a value is NULL, blank, or a known SECOP placeholder sentinel."""
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped == "-":
            return True
        return normalize_text(stripped) in SENTINEL_STRINGS
    return False


def _most_common_str(counter: Counter[str], fallback: str = "UNKNOWN") -> str:
    """Deterministic most-frequent string selector."""
    if not counter:
        return fallback
    return min(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0]


def _verify_monetary_schema_exact_decimal(
    con: duckdb.DuckDBPyConnection,
    qualified_table: str,
) -> bool:
    """Verify all monetary columns in gold_contracts are exact DECIMAL types in DuckDB."""
    parts = [p.strip('"') for p in qualified_table.split(".")]
    schema_name, tbl_name = (parts[0], parts[1]) if len(parts) == 2 else ("main", parts[0])
    rows = con.execute(
        """
        SELECT lower(column_name), upper(data_type)
        FROM information_schema.columns
        WHERE lower(table_schema) = lower(?) AND lower(table_name) = lower(?)
        """,
        [schema_name, tbl_name],
    ).fetchall()
    col_types = {str(name): str(dtype) for name, dtype in rows}
    return all(col_types.get(col, "").startswith("DECIMAL(") for col in MONETARY_COLUMNS)


def _load_external_quarantine_counts(
    con: duckdb.DuckDBPyConnection,
) -> tuple[int, dict[str, int], dict[str, int]]:
    """Load quarantine counts from any optional quarantine table in DuckDB."""
    global_q = 0
    by_source_q: dict[str, int] = defaultdict(int)
    by_buyer_q: dict[str, int] = defaultdict(int)

    for candidate in ("quarantine_contracts", "stg_quarantine_contracts", "bronze_quarantine"):
        qualified = find_table_qualified(con, candidate)
        if not qualified:
            continue
        cols = get_table_columns(con, qualified)
        src_col = "source_dataset" if "source_dataset" in cols else None
        buyer_col = next(
            (c for c in ("nit_entidad_norm", "nit_entidad_raw", "nit_entidad") if c in cols),
            None,
        )
        select_parts = [
            src_col if src_col else "NULL",
            buyer_col if buyer_col else "NULL",
        ]
        rows = con.execute(f"SELECT {', '.join(select_parts)} FROM {qualified}").fetchall()
        for src_val, buyer_val in rows:
            global_q += 1
            if src_val is not None:
                by_source_q[str(src_val)] += 1
            if buyer_val is not None:
                by_buyer_q[str(buyer_val)] += 1
        break

    return global_q, by_source_q, by_buyer_q


def _evaluate_scope_metrics(
    records: list[dict[str, Any]],
    *,
    metric_id: str,
    scope_type: str,
    scope_key: str,
    scope_label: str,
    schema_is_exact_decimal: bool,
    external_quarantine_count: int,
    dataset_version: str,
    cutoff_date: date,
) -> tuple[Any, ...]:
    """Compute exact PPDS quality metrics for a given slice of contract records."""
    total_records = len(records)
    total_checked_cells = sum(r["checked_cells"] for r in records)
    sentinel_or_null_count = sum(r["sentinel_or_null_cells"] for r in records)

    completeness_pct = _pct(total_checked_cells - sentinel_or_null_count, total_checked_cells)

    valid_dv_hits = sum(r["valid_dv_hits"] for r in records)
    valid_dian_dv_pct = _pct(valid_dv_hits, 2 * total_records)

    lz_hits = sum(r["leading_zero_hits"] for r in records)
    leading_zeros_preserved_pct = _pct(lz_hits, 2 * total_records)

    if schema_is_exact_decimal:
        exact_dec_records = sum(1 for r in records if r["exact_decimal_ok"])
    else:
        exact_dec_records = 0
    exact_decimal_pct = _pct(exact_dec_records, total_records)

    inline_quarantine = sum(1 for r in records if r["is_quarantine_candidate"])
    quarantine_count = int(external_quarantine_count + inline_quarantine)

    quarantine_penalty = _pct(quarantine_count, max(1, total_records + external_quarantine_count))
    raw_quality = (
        (W_COMPLETENESS * completeness_pct)
        + (W_DIAN_DV * valid_dian_dv_pct)
        + (W_LEADING_ZEROS * leading_zeros_preserved_pct)
        + (W_EXACT_DECIMAL * exact_decimal_pct)
        - quarantine_penalty
    )
    overall_quality_score = _clamp_pct(raw_quality)

    return (
        metric_id,
        scope_type,
        scope_key,
        scope_label,
        int(total_records),
        completeness_pct,
        valid_dian_dv_pct,
        leading_zeros_preserved_pct,
        exact_decimal_pct,
        int(sentinel_or_null_count),
        int(quarantine_count),
        overall_quality_score,
        dataset_version,
        cutoff_date,
    )


def run_ppds_data_quality(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Compute and materialize `main.gold_data_quality_metrics` across GLOBAL, SOURCE, and BUYER."""
    gold_contracts_tbl = find_table_qualified(con, "gold_contracts")
    if not gold_contracts_tbl:
        raise RuntimeError("Table 'gold_contracts' not found in DuckDB connection.")

    schema_is_exact_decimal = _verify_monetary_schema_exact_decimal(con, gold_contracts_tbl)
    ext_q_global, ext_q_source, ext_q_buyer = _load_external_quarantine_counts(con)

    canonical_name_by_entity: dict[str, str] = {}
    resolved_tbl = find_table_qualified(con, "gold_resolved_entities")
    if resolved_tbl:
        for eid, cname in con.execute(
            f"SELECT entity_id, canonical_name FROM {resolved_tbl}"
        ).fetchall():
            canonical_name_by_entity[str(eid)] = str(cname)

    contract_rows = con.execute(
        f"""
        SELECT
            id_contrato,
            ocid,
            id_proceso,
            source_dataset,
            dataset_version,
            cutoff_date,
            nit_entidad_raw,
            nit_entidad_norm,
            nombre_entidad,
            codigo_divipola,
            departamento,
            municipio,
            nit_contratista_raw,
            nit_contratista_norm,
            nombre_contratista,
            codigo_unspsc,
            modalidad_contratacion,
            tipo_contrato,
            estado_contrato,
            objeto_contrato,
            fecha_publicacion,
            fecha_firma,
            fecha_inicio,
            fecha_fin,
            fecha_constitucion_contratista,
            valor_contrato,
            valor_adiciones,
            valor_total,
            valor_pagado,
            presupuesto_oficial
        FROM {gold_contracts_tbl}
        ORDER BY id_contrato
        """
    ).fetchall()

    if not contract_rows:
        raise RuntimeError("Table 'gold_contracts' contains 0 rows.")

    dataset_version = str(contract_rows[0][4])
    cutoff_date: date = parse_iso_date(contract_rows[0][5])

    all_records: list[dict[str, Any]] = []
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_buyer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    buyer_names: dict[str, Counter[str]] = defaultdict(Counter)

    for row in contract_rows:
        (
            id_contrato,
            ocid,
            id_proceso,
            source_dataset,
            _ds_ver,
            _cutoff,
            nit_ent_raw,
            nit_ent_norm,
            nombre_entidad,
            codigo_divipola,
            departamento,
            municipio,
            nit_con_raw,
            nit_con_norm,
            nombre_contratista,
            codigo_unspsc,
            modalidad,
            tipo_contrato,
            estado_contrato,
            objeto_contrato,
            fecha_publicacion,
            fecha_firma,
            fecha_inicio,
            fecha_fin,
            fecha_constitucion,
            valor_contrato,
            valor_adiciones,
            valor_total,
            valor_pagado,
            presupuesto_oficial,
        ) = row

        checked_values = (
            id_contrato,
            ocid,
            id_proceso,
            source_dataset,
            nit_ent_raw,
            nombre_entidad,
            codigo_divipola,
            departamento,
            municipio,
            nit_con_raw,
            nombre_contratista,
            codigo_unspsc,
            modalidad,
            tipo_contrato,
            estado_contrato,
            objeto_contrato,
            fecha_publicacion,
            fecha_firma,
            fecha_inicio,
            fecha_fin,
            fecha_constitucion,
            valor_contrato,
            valor_total,
            presupuesto_oficial,
        )
        sentinel_or_null_cells = sum(1 for v in checked_values if _is_sentinel_or_null(v))

        ent_raw_s = "" if nit_ent_raw is None else str(nit_ent_raw)
        con_raw_s = "" if nit_con_raw is None else str(nit_con_raw)
        valid_dv_hits = int(validate_dian_dv(ent_raw_s)) + int(validate_dian_dv(con_raw_s))

        div_s = "" if codigo_divipola is None else str(codigo_divipola).strip()
        uns_s = "" if codigo_unspsc is None else str(codigo_unspsc).strip()
        div_ok = len(div_s) == 5 and div_s.isdigit()
        uns_ok = len(uns_s) == 8 and uns_s.isdigit()
        leading_zero_hits = int(div_ok) + int(uns_ok)

        monetary_raws = (
            valor_contrato,
            valor_adiciones,
            valor_total,
            valor_pagado,
            presupuesto_oficial,
        )
        all_decimal_instances = all(isinstance(v, Decimal) for v in monetary_raws)
        v_con = to_decimal(valor_contrato, CENT)
        v_add = to_decimal(valor_adiciones, CENT)
        v_tot = to_decimal(valor_total, CENT)
        v_pag = to_decimal(valor_pagado, CENT)
        v_pre = to_decimal(presupuesto_oficial, CENT)

        exact_decimal_ok = (
            all_decimal_instances
            and v_con >= ZERO_COP
            and v_add >= ZERO_COP
            and v_tot >= ZERO_COP
            and v_pag >= ZERO_COP
            and v_pre >= ZERO_COP
            and v_tot == (v_con + v_add).quantize(CENT, rounding=ROUND_HALF_UP)
        )

        dates_invalid = False
        if fecha_inicio is not None and fecha_fin is not None:
            dates_invalid = parse_iso_date(fecha_fin) < parse_iso_date(fecha_inicio)

        is_quarantine_candidate = (
            _is_sentinel_or_null(id_contrato)
            or v_con < ZERO_COP
            or v_tot < ZERO_COP
            or not div_ok
            or not uns_ok
            or dates_invalid
        )

        src_s = str(source_dataset)
        buyer_norm_s = str(nit_ent_norm)
        buyer_names[buyer_norm_s][str(nombre_entidad)] += 1

        rec = {
            "checked_cells": len(checked_values),
            "sentinel_or_null_cells": sentinel_or_null_cells,
            "valid_dv_hits": valid_dv_hits,
            "leading_zero_hits": leading_zero_hits,
            "exact_decimal_ok": exact_decimal_ok,
            "is_quarantine_candidate": is_quarantine_candidate,
        }
        all_records.append(rec)
        by_source[src_s].append(rec)
        by_buyer[buyer_norm_s].append(rec)

    metric_rows: list[tuple[Any, ...]] = []

    # 1. GLOBAL scope row
    metric_rows.append(
        _evaluate_scope_metrics(
            all_records,
            metric_id="GLOBAL:ALL",
            scope_type="GLOBAL",
            scope_key="ALL",
            scope_label="Consolidado Nacional SECOP",
            schema_is_exact_decimal=schema_is_exact_decimal,
            external_quarantine_count=ext_q_global,
            dataset_version=dataset_version,
            cutoff_date=cutoff_date,
        )
    )

    # 2. SOURCE scope rows
    for src_key in sorted(by_source.keys()):
        metric_rows.append(
            _evaluate_scope_metrics(
                by_source[src_key],
                metric_id=f"SOURCE:{src_key}",
                scope_type="SOURCE",
                scope_key=src_key,
                scope_label=SOURCE_LABELS.get(src_key, src_key.upper()),
                schema_is_exact_decimal=schema_is_exact_decimal,
                external_quarantine_count=ext_q_source.get(src_key, 0),
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
            )
        )

    # 3. BUYER scope rows
    for buyer_nit in sorted(by_buyer.keys()):
        buyer_eid = make_entity_id(buyer_nit, "BUYER")
        buyer_label = canonical_name_by_entity.get(
            buyer_eid,
            _most_common_str(buyer_names[buyer_nit]),
        )
        metric_rows.append(
            _evaluate_scope_metrics(
                by_buyer[buyer_nit],
                metric_id=f"BUYER:{buyer_nit}",
                scope_type="BUYER",
                scope_key=buyer_nit,
                scope_label=buyer_label,
                schema_is_exact_decimal=schema_is_exact_decimal,
                external_quarantine_count=ext_q_buyer.get(buyer_nit, 0),
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
            )
        )

    con.execute("DROP TABLE IF EXISTS main.gold_data_quality_metrics")
    con.execute(
        """
        CREATE TABLE main.gold_data_quality_metrics (
            metric_id VARCHAR PRIMARY KEY,
            scope_type VARCHAR NOT NULL,
            scope_key VARCHAR NOT NULL,
            scope_label VARCHAR NOT NULL,
            total_records INTEGER NOT NULL,
            completeness_pct DECIMAL(6,2) NOT NULL,
            valid_dian_dv_pct DECIMAL(6,2) NOT NULL,
            leading_zeros_preserved_pct DECIMAL(6,2) NOT NULL,
            exact_decimal_pct DECIMAL(6,2) NOT NULL,
            sentinel_or_null_count INTEGER NOT NULL,
            quarantine_count INTEGER NOT NULL,
            overall_quality_score DECIMAL(6,2) NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL
        )
        """
    )
    if metric_rows:
        con.executemany(
            f"INSERT INTO main.gold_data_quality_metrics VALUES ({', '.join(['?'] * 14)})",
            metric_rows,
        )

    return {
        "gold_data_quality_metrics": len(metric_rows),
    }
