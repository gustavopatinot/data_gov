"""Modo Colombia v2 Market Concentration (HHI) and Good Procurement Scoring engine.

Materializes two DS Gold tables into DuckDB matching contracts/gold_analytics.schema.json:
- gold_procurement_scores (per buyer nit_entidad_norm)
- gold_market_concentration (per sector codigo_unspsc)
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
    normalize_text,
    parse_iso_date,
    to_decimal,
)
from data_science.entity_resolution.nit_utils import make_entity_id, validate_dian_dv

HUNDRED = Decimal("100.00")
MAX_HHI = Decimal("10000.00")

# Normalized sentinel values that indicate missing/placeholder SECOP data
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

# Weights for transparency_score (sum = 1.00)
W_COMPLETE_FIELDS = Decimal("0.40")
W_VALID_DIAN_DV = Decimal("0.20")
W_OPEN_COMPETITION = Decimal("0.25")
W_MULTI_BIDDER = Decimal("0.15")

# Default penalty weights for integrity_score matching contracts/api_v1.openapi.yaml
W_RF001 = Decimal("1.0")
W_RF002 = Decimal("1.5")
W_RF003 = Decimal("1.0")
W_RF004 = Decimal("2.0")
W_RF005 = Decimal("1.0")


def _clamp_decimal(value: Decimal, lower: Decimal, upper: Decimal) -> Decimal:
    """Clamp an exact Decimal to [lower, upper] quantized to 2 decimal places."""
    bounded = min(upper, max(lower, value))
    return bounded.quantize(CENT, rounding=ROUND_HALF_UP)


def _pct(numerator: int | Decimal, denominator: int | Decimal) -> Decimal:
    """Compute exact percentage (0.00..100.00) using Decimal arithmetic only."""
    den = Decimal(denominator)
    if den <= Decimal("0"):
        return ZERO_COP
    num = Decimal(numerator)
    return _clamp_decimal((num * Decimal("100")) / den, ZERO_COP, HUNDRED)


def _is_populated(value: Any) -> bool:
    """Return True if a contract field is non-null, non-empty, and non-sentinel."""
    if value is None:
        return False
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped == "-":
            return False
        return normalize_text(stripped) not in SENTINEL_STRINGS
    return True


def _is_direct_contracting(modalidad: str | None) -> bool:
    """Check whether a contract modality corresponds to Contratación Directa."""
    if not modalidad:
        return False
    return normalize_text(modalidad) == "contratacion directa"


def _most_common_str(counter: Counter[str], fallback: str = "UNKNOWN") -> str:
    """Return deterministic most-frequent string (tie-breaking lexicographically)."""
    if not counter:
        return fallback
    return min(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0]


def classify_hhi_tier(hhi_index: Decimal) -> str:
    """Classify Herfindahl-Hirschman Index (0..10000) into standard antitrust tiers."""
    if hhi_index >= Decimal("2500.00"):
        return "HIGHLY_CONCENTRATED"
    if hhi_index >= Decimal("1500.00"):
        return "MODERATELY_CONCENTRATED"
    return "COMPETITIVE"


def run_market_and_procurement_scores(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Compute and materialize `gold_procurement_scores` and `gold_market_concentration`."""
    gold_contracts_tbl = find_table_qualified(con, "gold_contracts")
    if not gold_contracts_tbl:
        raise RuntimeError("Table 'gold_contracts' not found in DuckDB connection.")

    contract_rows = con.execute(
        f"""
        SELECT
            id_contrato,
            ocid,
            id_proceso,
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
            es_consorcio_ut,
            codigo_unspsc,
            descripcion_unspsc,
            sector,
            modalidad_contratacion,
            tipo_contrato,
            estado_contrato,
            objeto_contrato,
            fecha_publicacion,
            fecha_firma,
            fecha_inicio,
            fecha_fin,
            fecha_constitucion_contratista,
            numero_oferentes,
            valor_contrato,
            valor_total,
            presupuesto_oficial
        FROM {gold_contracts_tbl}
        ORDER BY id_contrato
        """
    ).fetchall()

    if not contract_rows:
        raise RuntimeError("Table 'gold_contracts' contains 0 rows.")

    dataset_version = str(contract_rows[0][3])
    cutoff_date: date = parse_iso_date(contract_rows[0][4])

    # Load canonical entity names if Entity Resolution has already run
    canonical_name_by_entity: dict[str, str] = {}
    resolved_tbl = find_table_qualified(con, "gold_resolved_entities")
    if resolved_tbl:
        for eid, cname in con.execute(
            f"SELECT entity_id, canonical_name FROM {resolved_tbl}"
        ).fetchall():
            canonical_name_by_entity[str(eid)] = str(cname)

    # Load red-flag contract hits per (nit_entidad_norm, rule_id)
    flags_by_buyer_rule: dict[tuple[str, str], set[str]] = defaultdict(set)
    red_flags_tbl = find_table_qualified(con, "gold_red_flags")
    if red_flags_tbl:
        for id_contrato_f, nit_ent_f, rule_id_f in con.execute(
            f"SELECT id_contrato, nit_entidad_norm, rule_id FROM {red_flags_tbl}"
        ).fetchall():
            flags_by_buyer_rule[(str(nit_ent_f), str(rule_id_f))].add(str(id_contrato_f))

    # Group contracts by buyer (nit_entidad_norm) and by sector (codigo_unspsc)
    contracts_by_buyer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    contracts_by_unspsc: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in contract_rows:
        (
            id_contrato,
            ocid,
            id_proceso,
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
            es_consorcio_ut,
            codigo_unspsc,
            descripcion_unspsc,
            sector,
            modalidad,
            tipo_contrato,
            estado_contrato,
            objeto_contrato,
            fecha_publicacion,
            fecha_firma,
            fecha_inicio,
            fecha_fin,
            fecha_constitucion,
            numero_oferentes,
            valor_contrato,
            valor_total,
            presupuesto_oficial,
        ) = row

        completeness_fields = (
            id_contrato,
            ocid,
            id_proceso,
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
            presupuesto_oficial,
        )

        rec = {
            "id_contrato": str(id_contrato),
            "nit_entidad_raw": "" if nit_ent_raw is None else str(nit_ent_raw),
            "nit_entidad_norm": str(nit_ent_norm),
            "nombre_entidad": str(nombre_entidad),
            "codigo_divipola": str(codigo_divipola),
            "departamento": str(departamento),
            "municipio": str(municipio),
            "nit_contratista_raw": "" if nit_con_raw is None else str(nit_con_raw),
            "nit_contratista_norm": str(nit_con_norm),
            "nombre_contratista": str(nombre_contratista),
            "es_consorcio_ut": bool(es_consorcio_ut),
            "codigo_unspsc": str(codigo_unspsc),
            "descripcion_unspsc": str(descripcion_unspsc),
            "sector": str(sector),
            "modalidad_contratacion": "" if modalidad is None else str(modalidad),
            "numero_oferentes": int(numero_oferentes) if numero_oferentes is not None else 0,
            "valor_total": to_decimal(valor_total, CENT),
            "populated_fields": sum(1 for val in completeness_fields if _is_populated(val)),
            "checked_fields": len(completeness_fields),
        }
        contracts_by_buyer[rec["nit_entidad_norm"]].append(rec)
        contracts_by_unspsc[rec["codigo_unspsc"]].append(rec)

    # ------------------------------------------------------------------
    # Part 1a: gold_procurement_scores (per nit_entidad_norm)
    # ------------------------------------------------------------------
    procurement_rows: list[tuple[Any, ...]] = []
    good_score_by_buyer: dict[str, Decimal] = {}

    for nit_ent in sorted(contracts_by_buyer.keys()):
        buyer_contracts = contracts_by_buyer[nit_ent]
        total_contratos = len(buyer_contracts)
        buyer_contract_ids = {c["id_contrato"] for c in buyer_contracts}

        buyer_eid = make_entity_id(nit_ent, "BUYER")
        nombre_entidad = canonical_name_by_entity.get(
            buyer_eid,
            _most_common_str(Counter(c["nombre_entidad"] for c in buyer_contracts)),
        )
        codigo_divipola = _most_common_str(Counter(c["codigo_divipola"] for c in buyer_contracts))
        departamento = _most_common_str(Counter(c["departamento"] for c in buyer_contracts))
        municipio = _most_common_str(Counter(c["municipio"] for c in buyer_contracts))

        valor_total_cop = sum(
            (c["valor_total"] for c in buyer_contracts),
            ZERO_COP,
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        total_populated = sum(c["populated_fields"] for c in buyer_contracts)
        total_checked = sum(c["checked_fields"] for c in buyer_contracts)
        pct_complete_fields = _pct(total_populated, total_checked)

        valid_dv_hits = sum(
            int(validate_dian_dv(c["nit_entidad_raw"]))
            + int(validate_dian_dv(c["nit_contratista_raw"]))
            for c in buyer_contracts
        )
        pct_valid_dian_dv = _pct(valid_dv_hits, 2 * total_contratos)

        open_comp_count = sum(
            1 for c in buyer_contracts if not _is_direct_contracting(c["modalidad_contratacion"])
        )
        pct_open_competition = _pct(open_comp_count, total_contratos)

        multi_bidder_count = sum(1 for c in buyer_contracts if c["numero_oferentes"] > 1)
        pct_multi_bidder = _pct(multi_bidder_count, total_contratos)

        transparency_score = _clamp_decimal(
            (W_COMPLETE_FIELDS * pct_complete_fields)
            + (W_VALID_DIAN_DV * pct_valid_dian_dv)
            + (W_OPEN_COMPETITION * pct_open_competition)
            + (W_MULTI_BIDDER * pct_multi_bidder),
            ZERO_COP,
            HUNDRED,
        )

        rf_rates: dict[str, Decimal] = {}
        for rule_id in ("RF-001", "RF-002", "RF-003", "RF-004", "RF-005"):
            flagged_ids = flags_by_buyer_rule.get((nit_ent, rule_id), set()) & buyer_contract_ids
            rf_rates[rule_id] = _pct(len(flagged_ids), total_contratos)

        integrity_penalty = (
            (W_RF001 * rf_rates["RF-001"])
            + (W_RF002 * rf_rates["RF-002"])
            + (W_RF003 * rf_rates["RF-003"])
            + (W_RF004 * rf_rates["RF-004"])
            + (W_RF005 * rf_rates["RF-005"])
        )
        integrity_score = _clamp_decimal(HUNDRED - integrity_penalty, ZERO_COP, HUNDRED)
        good_procurement_score = _clamp_decimal(
            (transparency_score + integrity_score) / Decimal("2"),
            ZERO_COP,
            HUNDRED,
        )
        good_score_by_buyer[nit_ent] = good_procurement_score

        procurement_rows.append(
            (
                nit_ent,
                nombre_entidad,
                codigo_divipola,
                departamento,
                municipio,
                int(total_contratos),
                valor_total_cop,
                transparency_score,
                integrity_score,
                good_procurement_score,
                pct_complete_fields,
                pct_valid_dian_dv,
                pct_open_competition,
                pct_multi_bidder,
                rf_rates["RF-001"],
                rf_rates["RF-002"],
                rf_rates["RF-003"],
                rf_rates["RF-004"],
                rf_rates["RF-005"],
                dataset_version,
                cutoff_date,
            )
        )

    con.execute("DROP TABLE IF EXISTS main.gold_procurement_scores")
    con.execute(
        """
        CREATE TABLE main.gold_procurement_scores (
            nit_entidad_norm VARCHAR PRIMARY KEY,
            nombre_entidad VARCHAR NOT NULL,
            codigo_divipola VARCHAR NOT NULL,
            departamento VARCHAR NOT NULL,
            municipio VARCHAR NOT NULL,
            total_contratos INTEGER NOT NULL,
            valor_total_cop DECIMAL(18,2) NOT NULL,
            transparency_score DECIMAL(6,2) NOT NULL,
            integrity_score DECIMAL(6,2) NOT NULL,
            good_procurement_score DECIMAL(6,2) NOT NULL,
            pct_complete_fields DECIMAL(6,2) NOT NULL,
            pct_valid_dian_dv DECIMAL(6,2) NOT NULL,
            pct_open_competition DECIMAL(6,2) NOT NULL,
            pct_multi_bidder DECIMAL(6,2) NOT NULL,
            rf001_rate_pct DECIMAL(6,2) NOT NULL,
            rf002_rate_pct DECIMAL(6,2) NOT NULL,
            rf003_rate_pct DECIMAL(6,2) NOT NULL,
            rf004_rate_pct DECIMAL(6,2) NOT NULL,
            rf005_rate_pct DECIMAL(6,2) NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL
        )
        """
    )
    if procurement_rows:
        con.executemany(
            f"INSERT INTO main.gold_procurement_scores VALUES ({', '.join(['?'] * 21)})",
            procurement_rows,
        )

    # ------------------------------------------------------------------
    # Part 1b: gold_market_concentration (per codigo_unspsc)
    # ------------------------------------------------------------------
    market_rows: list[tuple[Any, ...]] = []

    for codigo_unspsc in sorted(contracts_by_unspsc.keys()):
        sector_contracts = contracts_by_unspsc[codigo_unspsc]
        total_contratos = len(sector_contracts)
        descripcion_unspsc = _most_common_str(
            Counter(c["descripcion_unspsc"] for c in sector_contracts)
        )
        sector_name = _most_common_str(Counter(c["sector"] for c in sector_contracts))
        unique_buyers = len({c["nit_entidad_norm"] for c in sector_contracts})

        supplier_values: dict[str, Decimal] = defaultdict(lambda: ZERO_COP)
        supplier_raw_names: dict[str, Counter[str]] = defaultdict(Counter)

        for c in sector_contracts:
            sup_type = "CONSORTIUM_UT" if c["es_consorcio_ut"] else "SUPPLIER"
            sup_eid = make_entity_id(c["nit_contratista_norm"], sup_type)
            supplier_values[sup_eid] = (supplier_values[sup_eid] + c["valor_total"]).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            supplier_raw_names[sup_eid][c["nombre_contratista"]] += 1

        unique_suppliers = len(supplier_values)
        valor_total_cop = sum(
            (c["valor_total"] for c in sector_contracts),
            ZERO_COP,
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        ranked_suppliers = sorted(
            supplier_values.items(),
            key=lambda kv: (-kv[1], kv[0]),
        )
        top_supplier_entity_id = ranked_suppliers[0][0]
        top_supplier_name = canonical_name_by_entity.get(
            top_supplier_entity_id,
            _most_common_str(supplier_raw_names[top_supplier_entity_id]),
        )

        if valor_total_cop > ZERO_COP:
            hhi_raw = Decimal("0")
            for _sup_eid, sup_val in ranked_suppliers:
                share_pct = (sup_val * Decimal("100")) / valor_total_cop
                hhi_raw += share_pct * share_pct
            hhi_index = _clamp_decimal(hhi_raw, ZERO_COP, MAX_HHI)

            top4_val = sum((val for _eid, val in ranked_suppliers[:4]), ZERO_COP)
            top4_share_pct = _pct(top4_val, valor_total_cop)

            consortium_val = sum(
                (c["valor_total"] for c in sector_contracts if c["es_consorcio_ut"]),
                ZERO_COP,
            )
            consortium_share_pct = _pct(consortium_val, valor_total_cop)

            weighted_score_num = sum(
                (good_score_by_buyer[c["nit_entidad_norm"]] * c["valor_total"] for c in sector_contracts),
                Decimal("0"),
            )
            avg_good_procurement_score = _clamp_decimal(
                weighted_score_num / valor_total_cop,
                ZERO_COP,
                HUNDRED,
            )
        else:
            hhi_index = ZERO_COP
            top4_share_pct = ZERO_COP
            consortium_share_pct = ZERO_COP
            score_sum = sum(
                (good_score_by_buyer[c["nit_entidad_norm"]] for c in sector_contracts),
                Decimal("0"),
            )
            avg_good_procurement_score = _clamp_decimal(
                score_sum / Decimal(total_contratos),
                ZERO_COP,
                HUNDRED,
            )

        hhi_tier = classify_hhi_tier(hhi_index)
        single_bidder_count = sum(1 for c in sector_contracts if c["numero_oferentes"] == 1)
        single_bidder_pct = _pct(single_bidder_count, total_contratos)

        direct_count = sum(
            1 for c in sector_contracts if _is_direct_contracting(c["modalidad_contratacion"])
        )
        direct_contracting_pct = _pct(direct_count, total_contratos)

        market_rows.append(
            (
                codigo_unspsc,
                descripcion_unspsc,
                sector_name,
                int(total_contratos),
                int(unique_buyers),
                int(unique_suppliers),
                valor_total_cop,
                hhi_index,
                hhi_tier,
                top4_share_pct,
                single_bidder_pct,
                direct_contracting_pct,
                consortium_share_pct,
                avg_good_procurement_score,
                top_supplier_entity_id,
                top_supplier_name,
                dataset_version,
                cutoff_date,
            )
        )

    con.execute("DROP TABLE IF EXISTS main.gold_market_concentration")
    con.execute(
        """
        CREATE TABLE main.gold_market_concentration (
            codigo_unspsc VARCHAR PRIMARY KEY,
            descripcion_unspsc VARCHAR NOT NULL,
            sector VARCHAR NOT NULL,
            total_contratos INTEGER NOT NULL,
            unique_buyers INTEGER NOT NULL,
            unique_suppliers INTEGER NOT NULL,
            valor_total_cop DECIMAL(18,2) NOT NULL,
            hhi_index DECIMAL(10,2) NOT NULL,
            hhi_tier VARCHAR NOT NULL,
            top4_share_pct DECIMAL(6,2) NOT NULL,
            single_bidder_pct DECIMAL(6,2) NOT NULL,
            direct_contracting_pct DECIMAL(6,2) NOT NULL,
            consortium_share_pct DECIMAL(6,2) NOT NULL,
            avg_good_procurement_score DECIMAL(6,2) NOT NULL,
            top_supplier_entity_id VARCHAR NOT NULL,
            top_supplier_name VARCHAR NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL
        )
        """
    )
    if market_rows:
        con.executemany(
            f"INSERT INTO main.gold_market_concentration VALUES ({', '.join(['?'] * 18)})",
            market_rows,
        )

    return {
        "gold_procurement_scores": len(procurement_rows),
        "gold_market_concentration": len(market_rows),
    }
