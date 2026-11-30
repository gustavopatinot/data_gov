"""Auditable TED Open Data Service Competency Questions over Gold DuckDB tables.

Implements 6 deterministic, read-only SQL competency questions (`CQ-01`..`CQ-06`)
with SHA-256 `sql_hash` fingerprints and strict exact-decimal serialization
(every Decimal column serialized as exact `"0.00"` strings, never floats).
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import duckdb

from software.backend.app.schemas import (
    CompetencyQuestionListResponse,
    CompetencyQuestionMeta,
    CompetencyQuestionRunResponse,
    format_decimal,
    format_iso_date,
)


@dataclass(frozen=True)
class CompetencyQuestionSpec:
    question_id: str
    title: str
    category: str
    inspired_by: str
    description: str
    sql_template: str

    @property
    def sql_hash(self) -> str:
        normalized = " ".join(self.sql_template.strip().split())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


COMPETENCY_QUESTIONS: tuple[CompetencyQuestionSpec, ...] = (
    CompetencyQuestionSpec(
        question_id="CQ-01",
        title="Entidades con mayor proporción de Contratación Directa",
        category="Competencia y Transparencia",
        inspired_by="Opentender / PPDS",
        description=(
            "Identifica las entidades compradoras estatales con mayor porcentaje y valor "
            "contratado bajo modalidad de Contratación Directa."
        ),
        sql_template="""
SELECT
    c.nit_entidad_norm,
    c.nombre_entidad,
    c.departamento,
    COUNT(*)::INTEGER AS total_contratos,
    SUM(CASE WHEN LOWER(c.modalidad_contratacion) LIKE '%directa%' THEN 1 ELSE 0 END)::INTEGER AS contratos_directos,
    CAST(
        ROUND(
            100.0 * SUM(CASE WHEN LOWER(c.modalidad_contratacion) LIKE '%directa%' THEN 1 ELSE 0 END)
            / NULLIF(COUNT(*), 0),
            2
        ) AS DECIMAL(10,2)
    ) AS pct_contratacion_directa,
    CAST(COALESCE(SUM(c.valor_total), 0.00) AS DECIMAL(18,2)) AS valor_total_cop
FROM {gold_contracts} c
GROUP BY c.nit_entidad_norm, c.nombre_entidad, c.departamento
ORDER BY pct_contratacion_directa DESC, valor_total_cop DESC, c.nit_entidad_norm ASC
LIMIT 25
""",
    ),
    CompetencyQuestionSpec(
        question_id="CQ-02",
        title="Consorcios y Uniones Temporales con exposición a socios sancionados PACO/SIRI",
        category="Grafo Contractual y Sanciones",
        inspired_by="TED Graph / PACO",
        description=(
            "Cruza las membresías desagregadas de Consorcios y Uniones Temporales contra "
            "entidades con sanción PACO/SIRI vigente o contratos marcados con alerta PACO."
        ),
        sql_template="""
SELECT
    ut.id_contrato,
    ut.consortium_entity_id,
    ut.consortium_name,
    ut.member_entity_id,
    ut.member_nit_canonical,
    ut.member_name,
    CAST(ut.porcentaje_participacion AS DECIMAL(10,2)) AS porcentaje_participacion,
    CAST(ut.valor_participacion_cop AS DECIMAL(18,2)) AS valor_participacion_cop,
    COALESCE(m.tiene_sancion_paco, FALSE) AS socio_sancionado_paco,
    COALESCE(c.tiene_sancion_paco, FALSE) AS contrato_sancionado_paco,
    c.nombre_entidad,
    c.departamento
FROM {gold_ut_memberships} ut
LEFT JOIN {gold_resolved_entities} m ON m.entity_id = ut.member_entity_id
LEFT JOIN {gold_contracts} c ON c.id_contrato = ut.id_contrato
WHERE COALESCE(m.tiene_sancion_paco, FALSE) = TRUE
   OR COALESCE(c.tiene_sancion_paco, FALSE) = TRUE
ORDER BY ut.valor_participacion_cop DESC, ut.id_contrato ASC
LIMIT 50
""",
    ),
    CompetencyQuestionSpec(
        question_id="CQ-03",
        title="Sectores UNSPSC más concentrados (Índice HHI y proveedor dominante)",
        category="Concentración de Mercados",
        inspired_by="Opentender Markets",
        description=(
            "Calcula el Índice Herfindahl-Hirschman (HHI) exacto por código UNSPSC, número de "
            "proveedores únicos y el contratista dominante en cada mercado público."
        ),
        sql_template="""
WITH sector_totals AS (
    SELECT
        codigo_unspsc,
        COALESCE(MAX(descripcion_unspsc), codigo_unspsc) AS descripcion_unspsc,
        COALESCE(MAX(sector), 'Sin Sector') AS sector,
        COUNT(*)::INTEGER AS total_contratos,
        COUNT(DISTINCT nit_contratista_norm)::INTEGER AS unique_suppliers,
        CAST(COALESCE(SUM(valor_total), 0.00) AS DECIMAL(18,2)) AS valor_total_cop
    FROM {gold_contracts}
    GROUP BY codigo_unspsc
),
supplier_shares AS (
    SELECT
        c.codigo_unspsc,
        c.nit_contratista_norm,
        MAX(c.nombre_contratista) AS nombre_contratista,
        CAST(COALESCE(SUM(c.valor_total), 0.00) AS DECIMAL(18,2)) AS supplier_valor_cop,
        CASE
            WHEN st.valor_total_cop > 0 THEN (100.0 * SUM(c.valor_total) / st.valor_total_cop)
            ELSE 0.0
        END AS share_pct,
        ROW_NUMBER() OVER (
            PARTITION BY c.codigo_unspsc
            ORDER BY SUM(c.valor_total) DESC, c.nit_contratista_norm ASC
        ) AS rn
    FROM {gold_contracts} c
    JOIN sector_totals st ON st.codigo_unspsc = c.codigo_unspsc
    GROUP BY c.codigo_unspsc, c.nit_contratista_norm, st.valor_total_cop
),
hhi_calc AS (
    SELECT
        codigo_unspsc,
        CAST(ROUND(SUM(share_pct * share_pct), 2) AS DECIMAL(10,2)) AS hhi_index
    FROM supplier_shares
    GROUP BY codigo_unspsc
)
SELECT
    st.codigo_unspsc,
    st.descripcion_unspsc,
    st.sector,
    st.total_contratos,
    st.unique_suppliers,
    st.valor_total_cop,
    COALESCE(h.hhi_index, CAST(0.00 AS DECIMAL(10,2))) AS hhi_index,
    COALESCE(top_s.nombre_contratista, '') AS top_supplier_name,
    CAST(ROUND(COALESCE(top_s.share_pct, 0.0), 2) AS DECIMAL(10,2)) AS top_supplier_share_pct
FROM sector_totals st
LEFT JOIN hhi_calc h ON h.codigo_unspsc = st.codigo_unspsc
LEFT JOIN supplier_shares top_s ON top_s.codigo_unspsc = st.codigo_unspsc AND top_s.rn = 1
ORDER BY hhi_index DESC, st.valor_total_cop DESC, st.codigo_unspsc ASC
LIMIT 30
""",
    ),
    CompetencyQuestionSpec(
        question_id="CQ-04",
        title="Contratos con adiciones superiores al 50% — Ley 80 Art. 40",
        category="Integridad Contractual",
        inspired_by="Integridad Contractual",
        description=(
            "Lista todos los contratos cuyas adiciones acumuladas superan el tope legal del "
            "50% del valor inicial establecido en el Parágrafo del Artículo 40 de la Ley 80 de 1993."
        ),
        sql_template="""
SELECT
    c.id_contrato,
    c.nombre_entidad,
    c.nit_entidad_norm,
    c.nombre_contratista,
    c.departamento,
    c.codigo_divipola,
    CAST(c.valor_contrato AS DECIMAL(18,2)) AS valor_contrato,
    CAST(c.valor_adiciones AS DECIMAL(18,2)) AS valor_adiciones,
    CAST(c.valor_total AS DECIMAL(18,2)) AS valor_total,
    CAST(c.ratio_adiciones_pct AS DECIMAL(10,2)) AS ratio_adiciones_pct
FROM {gold_contracts} c
WHERE c.ratio_adiciones_pct > CAST(50.00 AS DECIMAL(10,2))
ORDER BY c.ratio_adiciones_pct DESC, c.valor_adiciones DESC, c.id_contrato ASC
LIMIT 50
""",
    ),
    CompetencyQuestionSpec(
        question_id="CQ-05",
        title="Pares Comprador ↔ Proveedor con alertas recurrentes de fraccionamiento (RF-001)",
        category="Patrones de Fraccionamiento",
        inspired_by="TED Graph / Ley 80",
        description=(
            "Agrupa pares Comprador ↔ Contratista con alertas recurrentes de fraccionamiento "
            "contractual o alertas RF-001 acumuladas sobre contratos en capa Gold."
        ),
        sql_template="""
SELECT
    c.nit_entidad_norm,
    c.nombre_entidad,
    c.nit_contratista_norm,
    c.nombre_contratista,
    c.departamento,
    COUNT(DISTINCT rf.id_contrato)::INTEGER AS contratos_alertados,
    COUNT(*)::INTEGER AS total_alertas,
    CAST(COALESCE(SUM(c.valor_total), 0.00) AS DECIMAL(18,2)) AS valor_total_cop
FROM {gold_red_flags} rf
JOIN {gold_contracts} c ON c.id_contrato = rf.id_contrato
WHERE UPPER(rf.rule_id) = 'RF-001'
   OR LOWER(rf.rule_name) LIKE '%fraccion%'
GROUP BY
    c.nit_entidad_norm,
    c.nombre_entidad,
    c.nit_contratista_norm,
    c.nombre_contratista,
    c.departamento
ORDER BY total_alertas DESC, valor_total_cop DESC
LIMIT 30
""",
    ),
    CompetencyQuestionSpec(
        question_id="CQ-06",
        title="Ranking territorial DIVIPOLA por gasto contratado y tasa de alertas",
        category="Análisis Territorial",
        inspired_by="USAspending Geo",
        description=(
            "Consolida el gasto público contratado, volumen de contratos y tasa de alertas "
            "Red Flag por departamento preservando el prefijo DIVIPOLA de 2 dígitos."
        ),
        sql_template="""
WITH flag_counts AS (
    SELECT
        id_contrato,
        COUNT(*)::INTEGER AS flags_cnt
    FROM {gold_red_flags}
    GROUP BY id_contrato
)
SELECT
    SUBSTR(c.codigo_divipola, 1, 2) AS codigo_departamento,
    c.departamento,
    COALESCE(MAX(c.region), 'Sin Región') AS region,
    COUNT(*)::INTEGER AS total_contratos,
    CAST(COALESCE(SUM(c.valor_total), 0.00) AS DECIMAL(18,2)) AS valor_total_cop,
    COALESCE(SUM(COALESCE(fc.flags_cnt, 0)), 0)::INTEGER AS total_alertas,
    CAST(
        ROUND(
            100.0 * SUM(CASE WHEN COALESCE(fc.flags_cnt, 0) > 0 THEN 1 ELSE 0 END)
            / NULLIF(COUNT(*), 0),
            2
        ) AS DECIMAL(10,2)
    ) AS tasa_alertas_pct
FROM {gold_contracts} c
LEFT JOIN flag_counts fc ON fc.id_contrato = c.id_contrato
GROUP BY SUBSTR(c.codigo_divipola, 1, 2), c.departamento
ORDER BY valor_total_cop DESC, codigo_departamento ASC
LIMIT 35
""",
    ),
)

_QUESTION_BY_ID: dict[str, CompetencyQuestionSpec] = {
    spec.question_id: spec for spec in COMPETENCY_QUESTIONS
}


def list_competency_questions() -> CompetencyQuestionListResponse:
    """Return metadata catalog for all 6 auditable Competency Questions."""
    return CompetencyQuestionListResponse(
        items=[
            CompetencyQuestionMeta(
                question_id=spec.question_id,
                title=spec.title,
                category=spec.category,
                inspired_by=spec.inspired_by,
                description=spec.description,
                sql_hash=spec.sql_hash,
            )
            for spec in COMPETENCY_QUESTIONS
        ]
    )


def get_competency_question_spec(question_id: str) -> CompetencyQuestionSpec | None:
    return _QUESTION_BY_ID.get(question_id.strip().upper())


def _serialize_cell(value: Any) -> Any:
    """Serialize DuckDB values strictly: Decimals -> exact '0.00' strings, Dates -> ISO."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format_decimal(value)
    if isinstance(value, (date, datetime)):
        return format_iso_date(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return format_decimal(Decimal(str(value)))
    return str(value)


def execute_competency_question(
    conn: duckdb.DuckDBPyConnection,
    tables: dict[str, str],
    question_id: str,
    *,
    dataset_version: str,
    cutoff_date: str,
) -> CompetencyQuestionRunResponse | None:
    """Execute a read-only Competency Question against resolved Gold DuckDB tables."""
    spec = get_competency_question_spec(question_id)
    if spec is None:
        return None

    sql_query = spec.sql_template.strip().format(
        gold_contracts=tables["gold_contracts"],
        gold_resolved_entities=tables["gold_resolved_entities"],
        gold_ut_memberships=tables["gold_ut_memberships"],
        gold_red_flags=tables["gold_red_flags"],
    )

    start = time.perf_counter()
    cursor = conn.execute(sql_query)
    columns = [desc[0] for desc in (cursor.description or [])]
    raw_rows = cursor.fetchall()
    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)

    rows: list[dict[str, object]] = [
        {col: _serialize_cell(val) for col, val in zip(columns, r, strict=False)}
        for r in raw_rows
    ]

    return CompetencyQuestionRunResponse(
        question_id=spec.question_id,
        title=spec.title,
        sql_query=sql_query,
        sql_hash=spec.sql_hash,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        elapsed_ms=elapsed_ms,
        dataset_version=dataset_version,
        cutoff_date=cutoff_date,
    )
