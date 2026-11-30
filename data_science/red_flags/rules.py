"""Auditable Ley 80 de 1993 / Ley 1150 de 2007 / Ley 1474 de 2011 Red Flag engine.

Materializes two DS Gold tables matching contracts/gold_analytics.schema.json:
- gold_red_flags
- gold_entity_risk_scores
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import duckdb

from data_science.common import (
    CENT,
    ZERO_COP,
    find_table_qualified,
    fmt_decimal,
    parse_iso_date,
    sha256_hex,
    to_decimal,
)


@dataclass(frozen=True)
class RuleSpec:
    """Immutable metadata for a forensic procurement red-flag rule."""

    rule_id: str
    rule_name: str
    legal_basis: str
    severity: str
    risk_points: int


@dataclass(frozen=True)
class RuleThresholds:
    """Calibrated thresholds for RF-001..RF-005 supporting ±10% sensitivity sweeps."""

    rf001_min_count: int = 3
    rf001_window_days: int = 30
    rf001_min_combined_cop: Decimal = Decimal("300000000.00")
    rf002_max_amendment_pct: Decimal = Decimal("50.00")
    rf003_max_pub_days: Decimal = Decimal("5.00")
    rf004_max_age_days: int = 90
    rf004_min_value_new_cop: Decimal = Decimal("500000000.00")
    rf005_min_modified_z: Decimal = Decimal("3.50")
    rf005_min_median_multiple: Decimal = Decimal("4.00")

    def scaled(self, factor: Decimal) -> RuleThresholds:
        """Return a perturbed threshold set scaled by `factor` (e.g. 0.90 or 1.10)."""
        return RuleThresholds(
            rf001_min_count=self.rf001_min_count,
            rf001_window_days=self.rf001_window_days,
            rf001_min_combined_cop=(self.rf001_min_combined_cop * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
            rf002_max_amendment_pct=(self.rf002_max_amendment_pct * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
            rf003_max_pub_days=(self.rf003_max_pub_days * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
            rf004_max_age_days=max(1, int((Decimal(self.rf004_max_age_days) * factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP))),
            rf004_min_value_new_cop=(self.rf004_min_value_new_cop * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
            rf005_min_modified_z=(self.rf005_min_modified_z * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
            rf005_min_median_multiple=(self.rf005_min_median_multiple * factor).quantize(
                CENT, rounding=ROUND_HALF_UP
            ),
        )


RULE_METADATA: dict[str, RuleSpec] = {
    "RF-001": RuleSpec(
        rule_id="RF-001",
        rule_name="CONTRACT_SPLITTING",
        legal_basis="Ley 80 de 1993 Art. 24 / Ley 1150 de 2007 Art. 2",
        severity="HIGH",
        risk_points=30,
    ),
    "RF-002": RuleSpec(
        rule_id="RF-002",
        rule_name="EXCESSIVE_AMENDMENT",
        legal_basis="Ley 80 de 1993 Art. 40 Parágrafo",
        severity="CRITICAL",
        risk_points=45,
    ),
    "RF-003": RuleSpec(
        rule_id="RF-003",
        rule_name="SINGLE_BIDDER_COMPETITIVE",
        legal_basis="Ley 1150 de 2007 Art. 2 / Principio de Selección Objetiva",
        severity="HIGH",
        risk_points=30,
    ),
    "RF-004": RuleSpec(
        rule_id="RF-004",
        rule_name="SANCTIONED_OR_NEW_SUPPLIER",
        legal_basis="Ley 1474 de 2011 Art. 90 / Régimen de Inhabilidades",
        severity="CRITICAL",
        risk_points=50,
    ),
    "RF-005": RuleSpec(
        rule_id="RF-005",
        rule_name="STATISTICAL_VALUE_OUTLIER",
        legal_basis="Ley 80 Art. 26 / Principio de Economía y Control Fiscal",
        severity="MEDIUM",
        risk_points=25,
    ),
}

# Canonical DuckDB SQL definitions directly executed and hashed (SHA-256 -> rule_sql_hash)
RULE_SQL_DEFINITIONS: dict[str, str] = {
    "RF-001": """
WITH direct_contracts AS (
    SELECT
        id_contrato,
        'ENT-' || nit_contratista_norm AS entity_id_contratista,
        nit_entidad_norm,
        codigo_familia_unspsc,
        fecha_firma,
        valor_contrato,
        dataset_version,
        cutoff_date,
        lineage_hash
    FROM gold_contracts
    WHERE modalidad_contratacion = 'Contratación Directa'
),
qualifying_windows AS (
    SELECT
        a.nit_entidad_norm,
        a.entity_id_contratista,
        a.codigo_familia_unspsc,
        a.fecha_firma AS window_start,
        COUNT(b.id_contrato) AS cnt_in_window,
        CAST(SUM(b.valor_contrato) AS DECIMAL(18,2)) AS sum_in_window
    FROM direct_contracts a
    JOIN direct_contracts b
      ON a.nit_entidad_norm = b.nit_entidad_norm
     AND a.entity_id_contratista = b.entity_id_contratista
     AND a.codigo_familia_unspsc = b.codigo_familia_unspsc
     AND b.fecha_firma >= a.fecha_firma
     AND DATE_DIFF('day', a.fecha_firma, b.fecha_firma) <= ?
    GROUP BY 1, 2, 3, 4
    HAVING COUNT(b.id_contrato) >= ?
       AND SUM(b.valor_contrato) >= CAST(? AS DECIMAL(18,2))
)
SELECT
    c.id_contrato,
    c.entity_id_contratista,
    c.nit_entidad_norm,
    CAST(MAX(w.sum_in_window) AS DECIMAL(18,2)) AS metric_value,
    MAX(w.cnt_in_window) AS window_count,
    c.codigo_familia_unspsc,
    c.dataset_version,
    c.cutoff_date,
    c.lineage_hash
FROM direct_contracts c
JOIN qualifying_windows w
  ON c.nit_entidad_norm = w.nit_entidad_norm
 AND c.entity_id_contratista = w.entity_id_contratista
 AND c.codigo_familia_unspsc = w.codigo_familia_unspsc
 AND c.fecha_firma >= w.window_start
 AND DATE_DIFF('day', w.window_start, c.fecha_firma) <= ?
GROUP BY
    c.id_contrato,
    c.entity_id_contratista,
    c.nit_entidad_norm,
    c.codigo_familia_unspsc,
    c.dataset_version,
    c.cutoff_date,
    c.lineage_hash
ORDER BY c.id_contrato
""".strip(),
    "RF-002": """
SELECT
    id_contrato,
    'ENT-' || nit_contratista_norm AS entity_id_contratista,
    nit_entidad_norm,
    CAST(
        ROUND((valor_adiciones * CAST(100 AS DECIMAL(18,2))) / valor_contrato, 2)
        AS DECIMAL(18,2)
    ) AS metric_value,
    valor_contrato,
    valor_adiciones,
    dataset_version,
    cutoff_date,
    lineage_hash
FROM gold_contracts
WHERE valor_contrato > CAST(0.00 AS DECIMAL(18,2))
  AND ((valor_adiciones * CAST(100 AS DECIMAL(18,2))) / valor_contrato) > CAST(? AS DECIMAL(18,2))
ORDER BY id_contrato
""".strip(),
    "RF-003": """
SELECT
    id_contrato,
    'ENT-' || nit_contratista_norm AS entity_id_contratista,
    nit_entidad_norm,
    CAST(dias_publicacion AS DECIMAL(18,2)) AS metric_value,
    modalidad_contratacion,
    numero_oferentes,
    dias_publicacion,
    dataset_version,
    cutoff_date,
    lineage_hash
FROM gold_contracts
WHERE modalidad_contratacion IN ('Licitación Pública', 'Selección Abreviada', 'Concurso de Méritos')
  AND numero_oferentes = 1
  AND CAST(dias_publicacion AS DECIMAL(18,2)) < CAST(? AS DECIMAL(18,2))
ORDER BY id_contrato
""".strip(),
    "RF-004": """
WITH ut_sanctioned AS (
    SELECT
        u.id_contrato,
        STRING_AGG(DISTINCT u.member_name || ' (' || u.member_nit_canonical || ')', ', ') AS sanctioned_members
    FROM gold_ut_memberships u
    JOIN gold_resolved_entities m
      ON u.member_entity_id = m.entity_id
    WHERE m.tiene_sancion_paco = TRUE
    GROUP BY u.id_contrato
)
SELECT
    c.id_contrato,
    'ENT-' || c.nit_contratista_norm AS entity_id_contratista,
    c.nit_entidad_norm,
    (c.tiene_sancion_paco OR COALESCE(re.tiene_sancion_paco, FALSE) OR us.sanctioned_members IS NOT NULL) AS is_sanctioned,
    us.sanctioned_members,
    CASE
        WHEN c.fecha_constitucion_contratista IS NOT NULL
        THEN DATE_DIFF('day', c.fecha_constitucion_contratista, c.fecha_firma)
        ELSE NULL
    END AS age_days,
    c.valor_contrato,
    c.valor_total,
    c.dataset_version,
    c.cutoff_date,
    c.lineage_hash
FROM gold_contracts c
LEFT JOIN gold_resolved_entities re
  ON ('ENT-' || c.nit_contratista_norm) = re.entity_id
LEFT JOIN ut_sanctioned us
  ON c.id_contrato = us.id_contrato
WHERE (c.tiene_sancion_paco = TRUE OR COALESCE(re.tiene_sancion_paco, FALSE) = TRUE OR us.sanctioned_members IS NOT NULL)
   OR (
       c.fecha_constitucion_contratista IS NOT NULL
       AND DATE_DIFF('day', c.fecha_constitucion_contratista, c.fecha_firma) < ?
       AND c.valor_contrato >= CAST(? AS DECIMAL(18,2))
   )
ORDER BY c.id_contrato
""".strip(),
    "RF-005": """
WITH class_medians AS (
    SELECT
        codigo_unspsc,
        COUNT(*) AS class_n,
        CAST(MEDIAN(valor_total) AS DECIMAL(18,2)) AS median_val
    FROM gold_contracts
    GROUP BY codigo_unspsc
    HAVING COUNT(*) >= 3
),
class_mad AS (
    SELECT
        c.codigo_unspsc,
        m.median_val,
        CAST(MEDIAN(ABS(c.valor_total - m.median_val)) AS DECIMAL(18,2)) AS mad_val
    FROM gold_contracts c
    JOIN class_medians m ON c.codigo_unspsc = m.codigo_unspsc
    GROUP BY c.codigo_unspsc, m.median_val
),
scored AS (
    SELECT
        c.id_contrato,
        'ENT-' || c.nit_contratista_norm AS entity_id_contratista,
        c.nit_entidad_norm,
        c.codigo_unspsc,
        c.valor_total,
        cm.median_val,
        cm.mad_val,
        CASE
            WHEN cm.mad_val > CAST(0.00 AS DECIMAL(18,2))
                THEN ROUND(
                    0.6745 * CAST(c.valor_total - cm.median_val AS DOUBLE) / CAST(cm.mad_val AS DOUBLE),
                    2
                )
            WHEN cm.median_val > CAST(0.00 AS DECIMAL(18,2))
                THEN ROUND(CAST(c.valor_total AS DOUBLE) / CAST(cm.median_val AS DOUBLE), 2)
            ELSE 0.0
        END AS modified_z_score,
        c.dataset_version,
        c.cutoff_date,
        c.lineage_hash
    FROM gold_contracts c
    JOIN class_mad cm ON c.codigo_unspsc = cm.codigo_unspsc
)
SELECT
    id_contrato,
    entity_id_contratista,
    nit_entidad_norm,
    codigo_unspsc,
    valor_total,
    median_val,
    mad_val,
    CAST(modified_z_score AS DECIMAL(18,2)) AS metric_value,
    dataset_version,
    cutoff_date,
    lineage_hash
FROM scored
WHERE modified_z_score >= CAST(? AS DOUBLE)
  AND median_val > CAST(0.00 AS DECIMAL(18,2))
  AND valor_total >= CAST(median_val * CAST(? AS DECIMAL(10,2)) AS DECIMAL(18,2))
ORDER BY id_contrato
""".strip(),
}


def compute_rule_sql_hash(rule_id: str) -> str:
    """Return deterministic 64-char SHA-256 hash of the canonical SQL definition for `rule_id`."""
    if rule_id not in RULE_SQL_DEFINITIONS:
        raise KeyError(f"Unknown red-flag rule_id: {rule_id}")
    return hashlib.sha256(RULE_SQL_DEFINITIONS[rule_id].encode("utf-8")).hexdigest()


def classify_risk_tier(risk_score: int) -> str:
    """Map aggregate entity risk score to governance risk tier."""
    if risk_score >= 60:
        return "CRITICAL"
    if risk_score >= 35:
        return "HIGH"
    if risk_score >= 15:
        return "MEDIUM"
    return "LOW"


def evaluate_red_flags(
    con: duckdb.DuckDBPyConnection,
    thresholds: RuleThresholds | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all 5 Ley 80/1150/1474 rules without mutating database tables.

    Useful both for batch materialization and for sensitivity perturbation analysis.
    """
    th = thresholds or RuleThresholds()
    if not find_table_qualified(con, "gold_contracts"):
        raise RuntimeError("Table 'gold_contracts' is required before evaluating red flags.")
    if not find_table_qualified(con, "gold_resolved_entities"):
        raise RuntimeError(
            "Table 'gold_resolved_entities' is required before evaluating red flags. "
            "Run Entity Resolution first."
        )

    flags: list[dict[str, Any]] = []

    def _append_flag(
        *,
        rule_id: str,
        id_contrato: str,
        entity_id_contratista: str,
        nit_entidad_norm: str,
        metric_value: Decimal,
        threshold_value: Decimal,
        explanation: str,
        dataset_version: str,
        cutoff_date: date,
        contract_lineage_hash: str,
    ) -> None:
        spec = RULE_METADATA[rule_id]
        sql_hash = compute_rule_sql_hash(rule_id)
        flag_id = f"{rule_id}-{id_contrato}"
        m_val = to_decimal(metric_value, CENT)
        t_val = to_decimal(threshold_value, CENT)
        lineage_hash = sha256_hex(
            flag_id,
            id_contrato,
            rule_id,
            sql_hash,
            fmt_decimal(m_val),
            fmt_decimal(t_val),
            dataset_version,
            cutoff_date.isoformat(),
            contract_lineage_hash,
        )
        flags.append(
            {
                "flag_id": flag_id,
                "id_contrato": str(id_contrato),
                "entity_id_contratista": str(entity_id_contratista),
                "nit_entidad_norm": str(nit_entidad_norm),
                "rule_id": spec.rule_id,
                "rule_name": spec.rule_name,
                "legal_basis": spec.legal_basis,
                "severity": spec.severity,
                "risk_points": spec.risk_points,
                "metric_value": m_val,
                "threshold_value": t_val,
                "explanation": explanation,
                "rule_sql_hash": sql_hash,
                "dataset_version": str(dataset_version),
                "cutoff_date": cutoff_date,
                "lineage_hash": lineage_hash,
            }
        )

    # RF-001: Contract Splitting (Fraccionamiento)
    rf1_rows = con.execute(
        RULE_SQL_DEFINITIONS["RF-001"],
        [
            th.rf001_window_days,
            th.rf001_min_count,
            fmt_decimal(th.rf001_min_combined_cop),
            th.rf001_window_days,
        ],
    ).fetchall()
    for row in rf1_rows:
        (
            id_contrato,
            ent_id,
            nit_ent,
            metric_val,
            win_cnt,
            fam_unspsc,
            ds_ver,
            cutoff,
            c_hash,
        ) = row
        m_dec = to_decimal(metric_val, CENT)
        explanation = (
            f"Posible fraccionamiento de contrato (RF-001): {int(win_cnt)} contratos de Contratación Directa "
            f"en la familia UNSPSC {fam_unspsc} dentro de {th.rf001_window_days} días por un acumulado de "
            f"{fmt_decimal(m_dec)} COP (umbral: {fmt_decimal(th.rf001_min_combined_cop)} COP)."
        )
        _append_flag(
            rule_id="RF-001",
            id_contrato=str(id_contrato),
            entity_id_contratista=str(ent_id),
            nit_entidad_norm=str(nit_ent),
            metric_value=m_dec,
            threshold_value=th.rf001_min_combined_cop,
            explanation=explanation,
            dataset_version=str(ds_ver),
            cutoff_date=parse_iso_date(cutoff),
            contract_lineage_hash=str(c_hash),
        )

    # RF-002: Excessive Amendment (> 50% Ley 80 Art. 40 Parágrafo)
    rf2_rows = con.execute(
        RULE_SQL_DEFINITIONS["RF-002"],
        [fmt_decimal(th.rf002_max_amendment_pct)],
    ).fetchall()
    for row in rf2_rows:
        (
            id_contrato,
            ent_id,
            nit_ent,
            metric_val,
            v_con,
            v_add,
            ds_ver,
            cutoff,
            c_hash,
        ) = row
        m_dec = to_decimal(metric_val, CENT)
        explanation = (
            f"Adición presupuestal excesiva (RF-002): adiciones por {fmt_decimal(v_add)} COP sobre valor "
            f"inicial de {fmt_decimal(v_con)} COP ({fmt_decimal(m_dec)}%), superando el tope legal de "
            f"{fmt_decimal(th.rf002_max_amendment_pct)}% (Ley 80 de 1993 Art. 40 Parágrafo)."
        )
        _append_flag(
            rule_id="RF-002",
            id_contrato=str(id_contrato),
            entity_id_contratista=str(ent_id),
            nit_entidad_norm=str(nit_ent),
            metric_value=m_dec,
            threshold_value=th.rf002_max_amendment_pct,
            explanation=explanation,
            dataset_version=str(ds_ver),
            cutoff_date=parse_iso_date(cutoff),
            contract_lineage_hash=str(c_hash),
        )

    # RF-003: Single Bidder in Competitive Tender with Short Publication Window
    rf3_rows = con.execute(
        RULE_SQL_DEFINITIONS["RF-003"],
        [fmt_decimal(th.rf003_max_pub_days)],
    ).fetchall()
    for row in rf3_rows:
        (
            id_contrato,
            ent_id,
            nit_ent,
            metric_val,
            modalidad,
            n_oferentes,
            dias_pub,
            ds_ver,
            cutoff,
            c_hash,
        ) = row
        m_dec = to_decimal(metric_val, CENT)
        explanation = (
            f"Oferente único con plazo reducido en proceso competitivo (RF-003): {modalidad} con "
            f"{int(n_oferentes)} oferente y solo {int(dias_pub)} días de publicación "
            f"(umbral mínimo: {fmt_decimal(th.rf003_max_pub_days)} días)."
        )
        _append_flag(
            rule_id="RF-003",
            id_contrato=str(id_contrato),
            entity_id_contratista=str(ent_id),
            nit_entidad_norm=str(nit_ent),
            metric_value=m_dec,
            threshold_value=th.rf003_max_pub_days,
            explanation=explanation,
            dataset_version=str(ds_ver),
            cutoff_date=parse_iso_date(cutoff),
            contract_lineage_hash=str(c_hash),
        )

    # RF-004: Sanctioned Supplier (Direct or UT Member) OR Newly Incorporated High-Value Supplier
    rf4_rows = con.execute(
        RULE_SQL_DEFINITIONS["RF-004"],
        [th.rf004_max_age_days, fmt_decimal(th.rf004_min_value_new_cop)],
    ).fetchall()
    for row in rf4_rows:
        (
            id_contrato,
            ent_id,
            nit_ent,
            is_sanctioned,
            sanctioned_members,
            age_days,
            v_con,
            v_tot,
            ds_ver,
            cutoff,
            c_hash,
        ) = row
        if bool(is_sanctioned):
            if sanctioned_members:
                explanation = (
                    f"Exposición a sanción PACO/SIRI vía integrante de Consorcio/UT (RF-004): "
                    f"miembro(s) inhabilitado(s) [{sanctioned_members}] en contrato por {fmt_decimal(v_tot)} COP."
                )
            else:
                explanation = (
                    f"Contratista con sanción PACO/SIRI vigente (RF-004): adjudicación por "
                    f"{fmt_decimal(v_tot)} COP bajo presunta inhabilidad (Ley 1474 de 2011 Art. 90)."
                )
            metric_val = to_decimal(v_tot, CENT)
            thresh_val = ZERO_COP
        else:
            age_int = int(age_days)
            explanation = (
                f"Contratista recién constituido de alto valor (RF-004): empresa constituida hace "
                f"{age_int} días (< {th.rf004_max_age_days} días) adjudicataria de contrato por "
                f"{fmt_decimal(v_con)} COP (>= {fmt_decimal(th.rf004_min_value_new_cop)} COP)."
            )
            metric_val = to_decimal(age_int, CENT)
            thresh_val = to_decimal(th.rf004_max_age_days, CENT)

        _append_flag(
            rule_id="RF-004",
            id_contrato=str(id_contrato),
            entity_id_contratista=str(ent_id),
            nit_entidad_norm=str(nit_ent),
            metric_value=metric_val,
            threshold_value=thresh_val,
            explanation=explanation,
            dataset_version=str(ds_ver),
            cutoff_date=parse_iso_date(cutoff),
            contract_lineage_hash=str(c_hash),
        )

    # RF-005: Statistical Value Outlier (Median + MAD per UNSPSC class)
    rf5_rows = con.execute(
        RULE_SQL_DEFINITIONS["RF-005"],
        [fmt_decimal(th.rf005_min_modified_z), fmt_decimal(th.rf005_min_median_multiple)],
    ).fetchall()
    for row in rf5_rows:
        (
            id_contrato,
            ent_id,
            nit_ent,
            unspsc,
            v_tot,
            med_val,
            mad_val,
            metric_val,
            ds_ver,
            cutoff,
            c_hash,
        ) = row
        m_dec = to_decimal(metric_val, CENT)
        explanation = (
            f"Valor atípico estadístico en clase UNSPSC {unspsc} (RF-005): monto {fmt_decimal(v_tot)} COP "
            f"frente a mediana de clase {fmt_decimal(med_val)} COP (MAD={fmt_decimal(mad_val)} COP, "
            f"modified_z={fmt_decimal(m_dec)} >= {fmt_decimal(th.rf005_min_modified_z)})."
        )
        _append_flag(
            rule_id="RF-005",
            id_contrato=str(id_contrato),
            entity_id_contratista=str(ent_id),
            nit_entidad_norm=str(nit_ent),
            metric_value=m_dec,
            threshold_value=th.rf005_min_modified_z,
            explanation=explanation,
            dataset_version=str(ds_ver),
            cutoff_date=parse_iso_date(cutoff),
            contract_lineage_hash=str(c_hash),
        )

    flags.sort(key=lambda f: (f["id_contrato"], f["rule_id"]))
    return flags


def run_red_flags(
    con: duckdb.DuckDBPyConnection,
    thresholds: RuleThresholds | None = None,
) -> dict[str, int]:
    """Evaluate all Red Flag rules and materialize `gold_red_flags` & `gold_entity_risk_scores`."""
    flags = evaluate_red_flags(con, thresholds=thresholds)

    # Materialize gold_red_flags
    con.execute("DROP TABLE IF EXISTS main.gold_red_flags")
    con.execute(
        """
        CREATE TABLE main.gold_red_flags (
            flag_id VARCHAR PRIMARY KEY,
            id_contrato VARCHAR NOT NULL,
            entity_id_contratista VARCHAR NOT NULL,
            nit_entidad_norm VARCHAR NOT NULL,
            rule_id VARCHAR NOT NULL,
            rule_name VARCHAR NOT NULL,
            legal_basis VARCHAR NOT NULL,
            severity VARCHAR NOT NULL,
            risk_points INTEGER NOT NULL,
            metric_value DECIMAL(18,2) NOT NULL,
            threshold_value DECIMAL(18,2) NOT NULL,
            explanation VARCHAR NOT NULL,
            rule_sql_hash VARCHAR NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL,
            lineage_hash VARCHAR NOT NULL
        )
        """
    )

    if flags:
        con.executemany(
            """
            INSERT INTO main.gold_red_flags VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            [
                (
                    f["flag_id"],
                    f["id_contrato"],
                    f["entity_id_contratista"],
                    f["nit_entidad_norm"],
                    f["rule_id"],
                    f["rule_name"],
                    f["legal_basis"],
                    f["severity"],
                    int(f["risk_points"]),
                    f["metric_value"],
                    f["threshold_value"],
                    f["explanation"],
                    f["rule_sql_hash"],
                    f["dataset_version"],
                    f["cutoff_date"],
                    f["lineage_hash"],
                )
                for f in flags
            ],
        )

    # Materialize gold_entity_risk_scores for every resolved entity (BUYER, SUPPLIER, CONSORTIUM_UT)
    entities = con.execute(
        """
        SELECT entity_id, canonical_name, entity_type, dataset_version, cutoff_date
        FROM main.gold_resolved_entities
        ORDER BY entity_id
        """
    ).fetchall()

    # Pre-fetch exact valor_total per contract for distinct valor_en_riesgo_cop calculation
    contract_values = {
        str(r[0]): to_decimal(r[1], CENT)
        for r in con.execute("SELECT id_contrato, valor_total FROM gold_contracts").fetchall()
    }

    flags_by_entity: dict[str, list[dict[str, Any]]] = {}
    for f in flags:
        flags_by_entity.setdefault(f["entity_id_contratista"], []).append(f)
        buyer_eid = f"BUY-{f['nit_entidad_norm']}"
        flags_by_entity.setdefault(buyer_eid, []).append(f)

    risk_rows: list[tuple[Any, ...]] = []
    for entity_id, canonical_name, entity_type, ds_ver, cutoff in entities:
        eflags = flags_by_entity.get(str(entity_id), [])
        total_flags = len(eflags)
        critical_flags = sum(1 for f in eflags if f["severity"] == "CRITICAL")
        high_flags = sum(1 for f in eflags if f["severity"] == "HIGH")
        medium_flags = sum(1 for f in eflags if f["severity"] == "MEDIUM")
        raw_score = sum(int(f["risk_points"]) for f in eflags)
        risk_score = min(100, raw_score)
        risk_tier = classify_risk_tier(risk_score)

        flagged_contract_ids = {f["id_contrato"] for f in eflags}
        valor_en_riesgo = sum(
            (contract_values.get(cid, ZERO_COP) for cid in flagged_contract_ids),
            ZERO_COP,
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        risk_rows.append(
            (
                str(entity_id),
                str(canonical_name),
                str(entity_type),
                total_flags,
                critical_flags,
                high_flags,
                medium_flags,
                risk_score,
                risk_tier,
                valor_en_riesgo,
                str(ds_ver),
                parse_iso_date(cutoff),
            )
        )

    con.execute("DROP TABLE IF EXISTS main.gold_entity_risk_scores")
    con.execute(
        """
        CREATE TABLE main.gold_entity_risk_scores (
            entity_id VARCHAR PRIMARY KEY,
            canonical_name VARCHAR NOT NULL,
            entity_type VARCHAR NOT NULL,
            total_flags INTEGER NOT NULL,
            critical_flags INTEGER NOT NULL,
            high_flags INTEGER NOT NULL,
            medium_flags INTEGER NOT NULL,
            risk_score INTEGER NOT NULL,
            risk_tier VARCHAR NOT NULL,
            valor_en_riesgo_cop DECIMAL(18,2) NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL
        )
        """
    )
    if risk_rows:
        con.executemany(
            """
            INSERT INTO main.gold_entity_risk_scores VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            risk_rows,
        )

    return {
        "gold_red_flags": len(flags),
        "gold_entity_risk_scores": len(risk_rows),
    }
