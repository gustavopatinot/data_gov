"""Read-only DuckDB repository for SECOP Intelligence Gold analytical tables.

Strictly queries ONLY pre-computed Gold tables defined in
``contracts/gold_analytics.schema.json``:
  - gold_contracts
  - gold_entity_summary
  - gold_resolved_entities
  - gold_ut_memberships
  - gold_entity_graph_edges
  - gold_red_flags
  - gold_entity_risk_scores

Every connection is opened with ``read_only=True`` per operation and closed
immediately so concurrent HTTP reads never lock offline batch pipelines.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import duckdb

from software.backend.app.competency_questions import execute_competency_question
from software.backend.app.schemas import (
    BuyerProfileResponse,
    BuyerTopSupplier,
    CompetencyQuestionRunResponse,
    ContractDetail,
    ContractListResponse,
    ContractSummary,
    DataQualityMetricItem,
    DataQualityResponse,
    DataQualityRuleItem,
    DepartmentMapMetric,
    DepartmentSummary,
    EntityGraphResponse,
    EntityListResponse,
    ExecutiveSummary,
    GoodProcurementItem,
    GoodProcurementResponse,
    GraphEdge,
    GraphNode,
    HealthResponse,
    MarketsAnalysisResponse,
    MarketSectorItem,
    ModalitySummary,
    MonthlySpendPoint,
    RedFlagItem,
    RedFlagListResponse,
    ResolvedEntityItem,
    SeverityCount,
    SpendingExplorerResponse,
    SpendingNode,
    SupplierConsortiumMembership,
    SupplierProfileResponse,
    SupplierTopBuyer,
    UtMembershipItem,
    format_decimal,
    format_iso_date,
)

GOLD_TABLES: tuple[str, ...] = (
    "gold_contracts",
    "gold_entity_summary",
    "gold_resolved_entities",
    "gold_ut_memberships",
    "gold_entity_graph_edges",
    "gold_red_flags",
    "gold_entity_risk_scores",
    "gold_market_concentration",
    "gold_procurement_scores",
    "gold_data_quality_metrics",
)

SEVERITY_CASE_SQL = """
CASE
    WHEN {col} = 'CRITICAL' THEN 4
    WHEN {col} = 'HIGH' THEN 3
    WHEN {col} = 'MEDIUM' THEN 2
    WHEN {col} = 'LOW' THEN 1
    ELSE 0
END
"""


def _parse_json_str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except json.JSONDecodeError:
            return [text]
    return []


def _to_decimal_param(raw: str) -> Decimal:
    return Decimal(raw.strip())


class GoldRepository:
    """Read-only analytical repository over pre-computed Gold DuckDB tables."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if not self.db_path.exists():
            raise FileNotFoundError(f"DuckDB database not found at {self.db_path}")
        conn = duckdb.connect(str(self.db_path), read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    def _resolve_tables(self, conn: duckdb.DuckDBPyConnection) -> dict[str, str]:
        """Resolve each Gold table name to its qualified schema.table identifier."""
        rows = conn.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_name IN (
                'gold_contracts',
                'gold_entity_summary',
                'gold_resolved_entities',
                'gold_ut_memberships',
                'gold_entity_graph_edges',
                'gold_red_flags',
                'gold_entity_risk_scores',
                'gold_market_concentration',
                'gold_procurement_scores',
                'gold_data_quality_metrics',
                'quarantine_contracts'
            )
            ORDER BY CASE WHEN table_schema = 'main' THEN 0 ELSE 1 END, table_schema
            """
        ).fetchall()
        resolved: dict[str, str] = {}
        for schema_name, table_name in rows:
            if table_name not in resolved:
                resolved[table_name] = f'"{schema_name}"."{table_name}"'
        return resolved

    def _require_table(self, tables: dict[str, str], name: str) -> str:
        if name not in tables:
            raise RuntimeError(f"Required Gold table '{name}' is not materialized in {self.db_path}")
        return tables[name]

    def get_health(self) -> HealthResponse:
        if not self.db_path.exists():
            return HealthResponse(
                status="degraded",
                db_connected=False,
                dataset_version="unavailable",
                cutoff_date="",
                gold_contracts_count=0,
                red_flags_count=0,
            )
        try:
            with self._connect() as conn:
                tables = self._resolve_tables(conn)
                if "gold_contracts" not in tables:
                    return HealthResponse(
                        status="degraded",
                        db_connected=True,
                        dataset_version="uninitialized",
                        cutoff_date="",
                        gold_contracts_count=0,
                        red_flags_count=0,
                    )
                t_contracts = tables["gold_contracts"]
                meta = conn.execute(
                    f"""
                    SELECT
                        COUNT(*)::BIGINT,
                        COALESCE(MAX(dataset_version), 'unknown'),
                        MAX(cutoff_date)
                    FROM {t_contracts}
                    """
                ).fetchone()
                contracts_count = int(meta[0]) if meta and meta[0] is not None else 0
                dataset_version = str(meta[1]) if meta and meta[1] is not None else "unknown"
                cutoff_date = format_iso_date(meta[2]) if meta else ""

                flags_count = 0
                if "gold_red_flags" in tables:
                    rf_row = conn.execute(
                        f"SELECT COUNT(*)::BIGINT FROM {tables['gold_red_flags']}"
                    ).fetchone()
                    flags_count = int(rf_row[0]) if rf_row and rf_row[0] is not None else 0

                return HealthResponse(
                    status="ok",
                    db_connected=True,
                    dataset_version=dataset_version,
                    cutoff_date=cutoff_date,
                    gold_contracts_count=contracts_count,
                    red_flags_count=flags_count,
                )
        except Exception:
            return HealthResponse(
                status="degraded",
                db_connected=False,
                dataset_version="error",
                cutoff_date="",
                gold_contracts_count=0,
                red_flags_count=0,
            )

    def get_lineage_metadata(self) -> tuple[str, str]:
        """Return (dataset_version, cutoff_date) from gold_contracts."""
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            row = conn.execute(
                f"""
                SELECT
                    COALESCE(MAX(dataset_version), 'unknown'),
                    MAX(cutoff_date)
                FROM {t_contracts}
                """
            ).fetchone()
            if not row:
                return ("unknown", "")
            return (str(row[0]), format_iso_date(row[1]))

    def get_executive_summary(self) -> ExecutiveSummary:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")
            t_entities = self._require_table(tables, "gold_resolved_entities")

            overview = conn.execute(
                f"""
                SELECT
                    COALESCE(MAX(dataset_version), 'unknown') AS dataset_version,
                    MAX(cutoff_date) AS cutoff_date,
                    COUNT(*)::BIGINT AS total_contracts,
                    COALESCE(SUM(valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop,
                    COALESCE(SUM(valor_adiciones), CAST(0.00 AS DECIMAL(18,2))) AS total_additions_cop
                FROM {t_contracts}
                """
            ).fetchone()

            entities_row = conn.execute(
                f"SELECT COUNT(*)::BIGINT FROM {t_entities}"
            ).fetchone()

            risk_row = conn.execute(
                f"""
                WITH flagged_contracts AS (
                    SELECT DISTINCT id_contrato FROM {t_flags}
                )
                SELECT
                    (SELECT COUNT(*)::BIGINT FROM {t_flags}) AS total_red_flags,
                    COUNT(fc.id_contrato)::BIGINT AS contracts_with_flags,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS value_at_risk_cop
                FROM flagged_contracts fc
                JOIN {t_contracts} c ON c.id_contrato = fc.id_contrato
                """
            ).fetchone()

            sev_rows = conn.execute(
                f"""
                SELECT severity, COUNT(*)::BIGINT AS cnt
                FROM {t_flags}
                GROUP BY severity
                ORDER BY {SEVERITY_CASE_SQL.format(col='severity')} DESC, severity ASC
                """
            ).fetchall()

            dept_rows = conn.execute(
                f"""
                WITH flag_counts AS (
                    SELECT id_contrato, COUNT(*)::BIGINT AS cnt
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    c.departamento,
                    SUBSTR(c.codigo_divipola, 1, 2) AS divipola_prefix,
                    COUNT(*)::BIGINT AS contracts,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop,
                    COALESCE(SUM(COALESCE(fc.cnt, 0)), 0)::BIGINT AS flags
                FROM {t_contracts} c
                LEFT JOIN flag_counts fc ON fc.id_contrato = c.id_contrato
                GROUP BY c.departamento, SUBSTR(c.codigo_divipola, 1, 2)
                ORDER BY total_value_cop DESC, c.departamento ASC
                """
            ).fetchall()

            mod_rows = conn.execute(
                f"""
                SELECT
                    modalidad_contratacion AS modalidad,
                    COUNT(*)::BIGINT AS contracts,
                    COALESCE(SUM(valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop
                FROM {t_contracts}
                GROUP BY modalidad_contratacion
                ORDER BY total_value_cop DESC, modalidad_contratacion ASC
                """
            ).fetchall()

            return ExecutiveSummary(
                dataset_version=str(overview[0]) if overview else "unknown",
                cutoff_date=format_iso_date(overview[1]) if overview else "",
                total_contracts=int(overview[2]) if overview else 0,
                total_value_cop=format_decimal(overview[3] if overview else Decimal("0.00")),
                total_additions_cop=format_decimal(overview[4] if overview else Decimal("0.00")),
                total_entities_resolved=int(entities_row[0]) if entities_row else 0,
                total_red_flags=int(risk_row[0]) if risk_row else 0,
                contracts_with_flags=int(risk_row[1]) if risk_row else 0,
                value_at_risk_cop=format_decimal(risk_row[2] if risk_row else Decimal("0.00")),
                by_severity=[
                    SeverityCount(severity=str(r[0]), count=int(r[1])) for r in sev_rows
                ],
                by_department=[
                    DepartmentSummary(
                        departamento=str(r[0]),
                        codigo_divipola_prefix=str(r[1]),
                        contracts=int(r[2]),
                        total_value_cop=format_decimal(r[3]),
                        flags=int(r[4]),
                    )
                    for r in dept_rows
                ],
                by_modality=[
                    ModalitySummary(
                        modalidad=str(r[0]),
                        contracts=int(r[1]),
                        total_value_cop=format_decimal(r[2]),
                    )
                    for r in mod_rows
                ],
            )

    def list_contracts(
        self,
        *,
        departamento: str | None = None,
        codigo_divipola: str | None = None,
        codigo_unspsc: str | None = None,
        modalidad: str | None = None,
        risk_tier: str | None = None,
        min_valor: str | None = None,
        max_valor: str | None = None,
        q: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> ContractListResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")

            where_clauses: list[str] = ["1=1"]
            params: list[Any] = []

            if departamento:
                where_clauses.append("LOWER(c.departamento) = LOWER(?)")
                params.append(departamento.strip())
            if codigo_divipola:
                where_clauses.append("c.codigo_divipola = ?")
                params.append(codigo_divipola.strip())
            if codigo_unspsc:
                where_clauses.append("c.codigo_unspsc LIKE ?")
                params.append(f"{codigo_unspsc.strip()}%")
            if modalidad:
                where_clauses.append("LOWER(c.modalidad_contratacion) LIKE LOWER(?)")
                params.append(f"%{modalidad.strip()}%")
            if risk_tier:
                tier = risk_tier.upper()
                if tier == "LOW":
                    where_clauses.append("COALESCE(fa.max_severity, 'LOW') IN ('LOW', 'NONE')")
                else:
                    where_clauses.append("COALESCE(fa.max_severity, 'NONE') = ?")
                    params.append(tier)
            if min_valor:
                where_clauses.append("c.valor_total >= CAST(? AS DECIMAL(18,2))")
                params.append(str(_to_decimal_param(min_valor)))
            if max_valor:
                where_clauses.append("c.valor_total <= CAST(? AS DECIMAL(18,2))")
                params.append(str(_to_decimal_param(max_valor)))
            if q:
                like_q = f"%{q.strip()}%"
                where_clauses.append(
                    """(
                        LOWER(c.id_contrato) LIKE LOWER(?)
                        OR LOWER(c.objeto_contrato) LIKE LOWER(?)
                        OR LOWER(c.nombre_entidad) LIKE LOWER(?)
                        OR LOWER(c.nombre_contratista) LIKE LOWER(?)
                        OR LOWER(c.nit_entidad_norm) LIKE LOWER(?)
                        OR LOWER(c.nit_contratista_norm) LIKE LOWER(?)
                        OR LOWER(c.municipio) LIKE LOWER(?)
                    )"""
                )
                params.extend([like_q] * 7)

            where_sql = " AND ".join(where_clauses)

            cte_sql = f"""
                WITH flag_agg AS (
                    SELECT
                        id_contrato,
                        COUNT(*)::INTEGER AS flags_count,
                        CASE MAX({SEVERITY_CASE_SQL.format(col='severity')})
                            WHEN 4 THEN 'CRITICAL'
                            WHEN 3 THEN 'HIGH'
                            WHEN 2 THEN 'MEDIUM'
                            WHEN 1 THEN 'LOW'
                            ELSE 'NONE'
                        END AS max_severity,
                        MAX({SEVERITY_CASE_SQL.format(col='severity')}) AS max_sev_rank
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
            """

            total_row = conn.execute(
                f"""
                {cte_sql}
                SELECT COUNT(*)::BIGINT
                FROM {t_contracts} c
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            total = int(total_row[0]) if total_row else 0

            rows = conn.execute(
                f"""
                {cte_sql}
                SELECT
                    c.id_contrato,
                    c.ocid,
                    c.source_dataset,
                    c.nombre_entidad,
                    c.nit_entidad_norm,
                    c.codigo_divipola,
                    c.departamento,
                    c.municipio,
                    c.nombre_contratista,
                    c.nit_contratista_norm,
                    c.es_consorcio_ut,
                    c.codigo_unspsc,
                    COALESCE(c.descripcion_unspsc, ''),
                    c.modalidad_contratacion,
                    COALESCE(c.tipo_contrato, ''),
                    c.estado_contrato,
                    c.objeto_contrato,
                    c.fecha_firma,
                    c.valor_contrato,
                    c.valor_adiciones,
                    c.valor_total,
                    COALESCE(fa.flags_count, 0) AS flags_count,
                    COALESCE(fa.max_severity, 'NONE') AS max_severity,
                    c.dataset_version,
                    c.cutoff_date,
                    c.lineage_hash
                FROM {t_contracts} c
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                WHERE {where_sql}
                ORDER BY
                    COALESCE(fa.max_sev_rank, 0) DESC,
                    COALESCE(fa.flags_count, 0) DESC,
                    c.valor_total DESC,
                    c.id_contrato ASC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

            items = [self._row_to_contract_summary(r) for r in rows]
            return ContractListResponse(total=total, limit=limit, offset=offset, items=items)

    def get_contract_detail(self, id_contrato: str) -> ContractDetail | None:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")
            t_ut = self._require_table(tables, "gold_ut_memberships")

            row = conn.execute(
                f"""
                WITH flag_agg AS (
                    SELECT
                        id_contrato,
                        COUNT(*)::INTEGER AS flags_count,
                        CASE MAX({SEVERITY_CASE_SQL.format(col='severity')})
                            WHEN 4 THEN 'CRITICAL'
                            WHEN 3 THEN 'HIGH'
                            WHEN 2 THEN 'MEDIUM'
                            WHEN 1 THEN 'LOW'
                            ELSE 'NONE'
                        END AS max_severity
                    FROM {t_flags}
                    WHERE id_contrato = ?
                    GROUP BY id_contrato
                )
                SELECT
                    c.id_contrato,
                    c.ocid,
                    c.source_dataset,
                    c.nombre_entidad,
                    c.nit_entidad_norm,
                    c.codigo_divipola,
                    c.departamento,
                    c.municipio,
                    c.nombre_contratista,
                    c.nit_contratista_norm,
                    c.es_consorcio_ut,
                    c.codigo_unspsc,
                    COALESCE(c.descripcion_unspsc, ''),
                    c.modalidad_contratacion,
                    COALESCE(c.tipo_contrato, ''),
                    c.estado_contrato,
                    c.objeto_contrato,
                    c.fecha_firma,
                    c.valor_contrato,
                    c.valor_adiciones,
                    c.valor_total,
                    COALESCE(fa.flags_count, 0),
                    COALESCE(fa.max_severity, 'NONE'),
                    c.dataset_version,
                    c.cutoff_date,
                    c.lineage_hash,
                    c.id_proceso,
                    c.fecha_publicacion,
                    c.fecha_inicio,
                    c.fecha_fin,
                    COALESCE(c.dias_publicacion, 0),
                    COALESCE(c.numero_oferentes, 0),
                    c.valor_pagado,
                    c.presupuesto_oficial,
                    c.ratio_adiciones_pct,
                    COALESCE(c.tiene_sancion_paco, FALSE)
                FROM {t_contracts} c
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                WHERE c.id_contrato = ?
                """,
                [id_contrato, id_contrato],
            ).fetchone()

            if row is None:
                return None

            flag_rows = conn.execute(
                f"""
                SELECT
                    rf.flag_id,
                    rf.id_contrato,
                    COALESCE(rf.entity_id_contratista, ''),
                    c.nombre_entidad,
                    c.nombre_contratista,
                    c.departamento,
                    c.valor_total,
                    rf.rule_id,
                    rf.rule_name,
                    rf.legal_basis,
                    rf.severity,
                    rf.risk_points,
                    rf.metric_value,
                    rf.threshold_value,
                    rf.explanation,
                    rf.rule_sql_hash,
                    rf.dataset_version,
                    rf.cutoff_date,
                    rf.lineage_hash
                FROM {t_flags} rf
                JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                WHERE rf.id_contrato = ?
                ORDER BY {SEVERITY_CASE_SQL.format(col='rf.severity')} DESC, rf.risk_points DESC, rf.flag_id ASC
                """,
                [id_contrato],
            ).fetchall()

            ut_rows = conn.execute(
                f"""
                SELECT
                    member_entity_id,
                    member_nit_canonical,
                    member_name,
                    porcentaje_participacion,
                    valor_participacion_cop
                FROM {t_ut}
                WHERE id_contrato = ?
                ORDER BY porcentaje_participacion DESC, member_name ASC
                """,
                [id_contrato],
            ).fetchall()

            summary = self._row_to_contract_summary(row[:26])
            return ContractDetail(
                **summary.model_dump(),
                id_proceso=str(row[26]),
                fecha_publicacion=format_iso_date(row[27]),
                fecha_inicio=format_iso_date(row[28]),
                fecha_fin=format_iso_date(row[29]),
                dias_publicacion=int(row[30]),
                numero_oferentes=int(row[31]),
                valor_pagado=format_decimal(row[32]),
                presupuesto_oficial=format_decimal(row[33]),
                ratio_adiciones_pct=format_decimal(row[34]),
                tiene_sancion_paco=bool(row[35]),
                red_flags=[self._row_to_red_flag(fr) for fr in flag_rows],
                ut_members=[
                    UtMembershipItem(
                        member_entity_id=str(u[0]),
                        member_nit_canonical=str(u[1]),
                        member_name=str(u[2]),
                        porcentaje_participacion=format_decimal(u[3]),
                        valor_participacion_cop=format_decimal(u[4]),
                    )
                    for u in ut_rows
                ],
            )

    def list_entities(
        self,
        *,
        entity_type: str | None = None,
        risk_tier: str | None = None,
        q: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> EntityListResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_entities = self._require_table(tables, "gold_resolved_entities")
            t_scores = self._require_table(tables, "gold_entity_risk_scores")

            where_clauses: list[str] = ["1=1"]
            params: list[Any] = []

            if entity_type:
                where_clauses.append("UPPER(e.entity_type) = UPPER(?)")
                params.append(entity_type.strip())
            if risk_tier:
                where_clauses.append("UPPER(COALESCE(s.risk_tier, 'LOW')) = UPPER(?)")
                params.append(risk_tier.strip())
            if q:
                like_q = f"%{q.strip()}%"
                where_clauses.append(
                    """(
                        LOWER(e.canonical_name) LIKE LOWER(?)
                        OR LOWER(e.nit_canonical) LIKE LOWER(?)
                        OR LOWER(COALESCE(e.aliases_json, '')) LIKE LOWER(?)
                        OR LOWER(COALESCE(e.raw_nits_json, '')) LIKE LOWER(?)
                        OR LOWER(e.entity_id) LIKE LOWER(?)
                    )"""
                )
                params.extend([like_q] * 5)

            where_sql = " AND ".join(where_clauses)

            total_row = conn.execute(
                f"""
                SELECT COUNT(*)::BIGINT
                FROM {t_entities} e
                LEFT JOIN {t_scores} s ON s.entity_id = e.entity_id
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            total = int(total_row[0]) if total_row else 0

            rows = conn.execute(
                f"""
                SELECT
                    e.entity_id,
                    e.nit_canonical,
                    COALESCE(e.dv_valido, FALSE),
                    e.canonical_name,
                    e.entity_type,
                    e.aliases_json,
                    e.raw_nits_json,
                    COALESCE(e.total_contratos, 0),
                    e.valor_total_cop,
                    COALESCE(e.tiene_sancion_paco, FALSE),
                    COALESCE(s.risk_score, 0) AS risk_score,
                    COALESCE(s.risk_tier, 'LOW') AS risk_tier,
                    COALESCE(s.total_flags, 0) AS total_flags
                FROM {t_entities} e
                LEFT JOIN {t_scores} s ON s.entity_id = e.entity_id
                WHERE {where_sql}
                ORDER BY
                    COALESCE(s.risk_score, 0) DESC,
                    COALESCE(s.total_flags, 0) DESC,
                    e.valor_total_cop DESC,
                    e.entity_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

            items = [
                ResolvedEntityItem(
                    entity_id=str(r[0]),
                    nit_canonical=str(r[1]),
                    dv_valido=bool(r[2]),
                    canonical_name=str(r[3]),
                    entity_type=str(r[4]),
                    aliases=_parse_json_str_list(r[5]),
                    raw_nits=_parse_json_str_list(r[6]),
                    total_contratos=int(r[7]),
                    valor_total_cop=format_decimal(r[8]),
                    tiene_sancion_paco=bool(r[9]),
                    risk_score=int(r[10]),
                    risk_tier=str(r[11]),
                    total_flags=int(r[12]),
                )
                for r in rows
            ]
            return EntityListResponse(total=total, limit=limit, offset=offset, items=items)

    def get_entity_graph(self, entity_id: str) -> EntityGraphResponse | None:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_entities = self._require_table(tables, "gold_resolved_entities")
            t_scores = self._require_table(tables, "gold_entity_risk_scores")
            t_edges = self._require_table(tables, "gold_entity_graph_edges")

            center_row = conn.execute(
                f"""
                SELECT
                    e.entity_id,
                    e.canonical_name,
                    e.entity_type,
                    COALESCE(s.risk_tier, 'LOW'),
                    COALESCE(e.tiene_sancion_paco, FALSE)
                FROM {t_entities} e
                LEFT JOIN {t_scores} s ON s.entity_id = e.entity_id
                WHERE e.entity_id = ?
                """,
                [entity_id],
            ).fetchone()

            direct_edges = conn.execute(
                f"""
                SELECT
                    edge_id,
                    source_id,
                    source_label,
                    source_type,
                    target_id,
                    target_label,
                    target_type,
                    relation_type,
                    weight_count,
                    total_valor_cop,
                    sample_contract_id
                FROM {t_edges}
                WHERE source_id = ? OR target_id = ?
                ORDER BY total_valor_cop DESC, edge_id ASC
                """,
                [entity_id, entity_id],
            ).fetchall()

            if center_row is None and not direct_edges:
                return None

            # Expand 2nd hop for any connected CONSORTIUM_UT so Buyer <-> UT <-> Members are visible
            consortium_neighbors: set[str] = set()
            for e in direct_edges:
                if str(e[3]) == "CONSORTIUM_UT" and str(e[1]) != entity_id:
                    consortium_neighbors.add(str(e[1]))
                if str(e[6]) == "CONSORTIUM_UT" and str(e[4]) != entity_id:
                    consortium_neighbors.add(str(e[4]))

            all_edge_rows = list(direct_edges)
            seen_edge_ids = {str(e[0]) for e in direct_edges}

            if consortium_neighbors:
                placeholders = ", ".join(["?"] * len(consortium_neighbors))
                neighbor_list = sorted(consortium_neighbors)
                extra_edges = conn.execute(
                    f"""
                    SELECT
                        edge_id,
                        source_id,
                        source_label,
                        source_type,
                        target_id,
                        target_label,
                        target_type,
                        relation_type,
                        weight_count,
                        total_valor_cop,
                        sample_contract_id
                    FROM {t_edges}
                    WHERE (source_id IN ({placeholders}) OR target_id IN ({placeholders}))
                      AND relation_type IN ('MEMBER_OF', 'CONSORTIUM_MEMBER', 'PARTICIPATES_IN', 'AWARDED_TO')
                    ORDER BY total_valor_cop DESC, edge_id ASC
                    LIMIT 40
                    """,
                    [*neighbor_list, *neighbor_list],
                ).fetchall()
                for e in extra_edges:
                    if str(e[0]) not in seen_edge_ids:
                        seen_edge_ids.add(str(e[0]))
                        all_edge_rows.append(e)

            node_stubs: dict[str, tuple[str, str]] = {}
            if center_row is not None:
                node_stubs[str(center_row[0])] = (str(center_row[1]), str(center_row[2]))

            edges: list[GraphEdge] = []
            for e in all_edge_rows:
                src_id, src_label, src_type = str(e[1]), str(e[2]), str(e[3])
                tgt_id, tgt_label, tgt_type = str(e[4]), str(e[5]), str(e[6])
                node_stubs.setdefault(src_id, (src_label, src_type))
                node_stubs.setdefault(tgt_id, (tgt_label, tgt_type))
                edges.append(
                    GraphEdge(
                        edge_id=str(e[0]),
                        source=src_id,
                        target=tgt_id,
                        relation_type=str(e[7]),
                        weight_count=int(e[8]),
                        total_valor_cop=format_decimal(e[9]),
                        sample_contract_id=str(e[10] or ""),
                    )
                )

            # Enrich all discovered node IDs from gold_resolved_entities + gold_entity_risk_scores
            node_ids = sorted(node_stubs.keys())
            enriched: dict[str, tuple[str, str, str, bool]] = {}
            if node_ids:
                placeholders = ", ".join(["?"] * len(node_ids))
                meta_rows = conn.execute(
                    f"""
                    SELECT
                        e.entity_id,
                        e.canonical_name,
                        e.entity_type,
                        COALESCE(s.risk_tier, 'LOW'),
                        COALESCE(e.tiene_sancion_paco, FALSE)
                    FROM {t_entities} e
                    LEFT JOIN {t_scores} s ON s.entity_id = e.entity_id
                    WHERE e.entity_id IN ({placeholders})
                    """,
                    node_ids,
                ).fetchall()
                for m in meta_rows:
                    enriched[str(m[0])] = (str(m[1]), str(m[2]), str(m[3]), bool(m[4]))

            nodes: list[GraphNode] = []
            for nid in node_ids:
                if nid in enriched:
                    label, ntype, risk_tier, sanctioned = enriched[nid]
                else:
                    label, ntype = node_stubs[nid]
                    if ntype == "PACO_SANCTION":
                        risk_tier, sanctioned = "CRITICAL", True
                    else:
                        risk_tier, sanctioned = "LOW", False
                nodes.append(
                    GraphNode(
                        id=nid,
                        label=label,
                        node_type=ntype,
                        risk_tier=risk_tier,
                        sanctioned=sanctioned,
                    )
                )

            return EntityGraphResponse(
                center_entity_id=entity_id,
                nodes=nodes,
                edges=edges,
            )

    def list_red_flags(
        self,
        *,
        rule_id: str | None = None,
        severity: str | None = None,
        departamento: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> RedFlagListResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_flags = self._require_table(tables, "gold_red_flags")
            t_contracts = self._require_table(tables, "gold_contracts")

            where_clauses: list[str] = ["1=1"]
            params: list[Any] = []

            if rule_id:
                where_clauses.append("UPPER(rf.rule_id) = UPPER(?)")
                params.append(rule_id.strip())
            if severity:
                where_clauses.append("UPPER(rf.severity) = UPPER(?)")
                params.append(severity.strip())
            if departamento:
                where_clauses.append("LOWER(c.departamento) = LOWER(?)")
                params.append(departamento.strip())

            where_sql = " AND ".join(where_clauses)

            total_row = conn.execute(
                f"""
                SELECT COUNT(*)::BIGINT
                FROM {t_flags} rf
                LEFT JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                WHERE {where_sql}
                """,
                params,
            ).fetchone()
            total = int(total_row[0]) if total_row else 0

            rows = conn.execute(
                f"""
                SELECT
                    rf.flag_id,
                    rf.id_contrato,
                    COALESCE(rf.entity_id_contratista, ''),
                    COALESCE(c.nombre_entidad, ''),
                    COALESCE(c.nombre_contratista, ''),
                    COALESCE(c.departamento, ''),
                    COALESCE(c.valor_total, CAST(0.00 AS DECIMAL(18,2))),
                    rf.rule_id,
                    rf.rule_name,
                    rf.legal_basis,
                    rf.severity,
                    rf.risk_points,
                    rf.metric_value,
                    rf.threshold_value,
                    rf.explanation,
                    rf.rule_sql_hash,
                    rf.dataset_version,
                    rf.cutoff_date,
                    rf.lineage_hash
                FROM {t_flags} rf
                LEFT JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                WHERE {where_sql}
                ORDER BY
                    {SEVERITY_CASE_SQL.format(col='rf.severity')} DESC,
                    rf.risk_points DESC,
                    COALESCE(c.valor_total, CAST(0.00 AS DECIMAL(18,2))) DESC,
                    rf.flag_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

            return RedFlagListResponse(
                total=total,
                limit=limit,
                offset=offset,
                items=[self._row_to_red_flag(r) for r in rows],
            )

    def fetch_search_candidates(
        self,
        *,
        departamento: str | None = None,
        codigo_divipola: str | None = None,
        codigo_unspsc: str | None = None,
        modalidad: str | None = None,
        min_valor: str | None = None,
        max_valor: str | None = None,
        only_flagged: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch pre-filtered Gold contract candidates with flag metadata for fallback hybrid search/RAG."""
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")

            where_clauses: list[str] = ["1=1"]
            params: list[Any] = []

            if departamento:
                where_clauses.append("LOWER(c.departamento) = LOWER(?)")
                params.append(departamento.strip())
            if codigo_divipola:
                where_clauses.append("c.codigo_divipola = ?")
                params.append(codigo_divipola.strip())
            if codigo_unspsc:
                where_clauses.append("c.codigo_unspsc LIKE ?")
                params.append(f"{codigo_unspsc.strip()}%")
            if modalidad:
                where_clauses.append("LOWER(c.modalidad_contratacion) LIKE LOWER(?)")
                params.append(f"%{modalidad.strip()}%")
            if min_valor:
                where_clauses.append("c.valor_total >= CAST(? AS DECIMAL(18,2))")
                params.append(str(_to_decimal_param(min_valor)))
            if max_valor:
                where_clauses.append("c.valor_total <= CAST(? AS DECIMAL(18,2))")
                params.append(str(_to_decimal_param(max_valor)))
            if only_flagged:
                where_clauses.append("COALESCE(fa.flags_count, 0) > 0")

            where_sql = " AND ".join(where_clauses)

            rows = conn.execute(
                f"""
                WITH flag_agg AS (
                    SELECT
                        id_contrato,
                        COUNT(*)::INTEGER AS flags_count,
                        STRING_AGG(DISTINCT rule_id, ',' ORDER BY rule_id) AS rule_ids,
                        STRING_AGG(DISTINCT rule_name || ' ' || explanation, ' ') AS flag_text
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    c.id_contrato,
                    c.nombre_entidad,
                    c.nombre_contratista,
                    c.departamento,
                    c.municipio,
                    c.modalidad_contratacion,
                    COALESCE(c.descripcion_unspsc, ''),
                    c.objeto_contrato,
                    c.valor_total,
                    c.valor_adiciones,
                    COALESCE(c.tiene_sancion_paco, FALSE),
                    COALESCE(fa.flags_count, 0),
                    COALESCE(fa.rule_ids, ''),
                    COALESCE(fa.flag_text, ''),
                    c.dataset_version,
                    c.cutoff_date,
                    c.lineage_hash
                FROM {t_contracts} c
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                WHERE {where_sql}
                ORDER BY c.valor_total DESC, c.id_contrato ASC
                """,
                params,
            ).fetchall()

            candidates: list[dict[str, Any]] = []
            for r in rows:
                rule_ids = [x for x in str(r[12]).split(",") if x]
                candidates.append(
                    {
                        "id_contrato": str(r[0]),
                        "nombre_entidad": str(r[1]),
                        "nombre_contratista": str(r[2]),
                        "departamento": str(r[3]),
                        "municipio": str(r[4]),
                        "modalidad_contratacion": str(r[5]),
                        "descripcion_unspsc": str(r[6]),
                        "objeto_contrato": str(r[7]),
                        "valor_total": format_decimal(r[8]),
                        "valor_adiciones": format_decimal(r[9]),
                        "tiene_sancion_paco": bool(r[10]),
                        "flags_count": int(r[11]),
                        "red_flag_rules": rule_ids,
                        "flag_text": str(r[13]),
                        "dataset_version": str(r[14]),
                        "cutoff_date": format_iso_date(r[15]),
                        "lineage_hash": str(r[16]),
                    }
                )
            return candidates

    @staticmethod
    def _row_to_contract_summary(r: tuple[Any, ...]) -> ContractSummary:
        return ContractSummary(
            id_contrato=str(r[0]),
            ocid=str(r[1]),
            source_dataset=str(r[2]),
            nombre_entidad=str(r[3]),
            nit_entidad_norm=str(r[4]),
            codigo_divipola=str(r[5]),
            departamento=str(r[6]),
            municipio=str(r[7]),
            nombre_contratista=str(r[8]),
            nit_contratista_norm=str(r[9]),
            es_consorcio_ut=bool(r[10]),
            codigo_unspsc=str(r[11]),
            descripcion_unspsc=str(r[12]),
            modalidad_contratacion=str(r[13]),
            tipo_contrato=str(r[14]),
            estado_contrato=str(r[15]),
            objeto_contrato=str(r[16]),
            fecha_firma=format_iso_date(r[17]),
            valor_contrato=format_decimal(r[18]),
            valor_adiciones=format_decimal(r[19]),
            valor_total=format_decimal(r[20]),
            flags_count=int(r[21]),
            max_severity=str(r[22]),
            dataset_version=str(r[23]),
            cutoff_date=format_iso_date(r[24]),
            lineage_hash=str(r[25]),
        )

    @staticmethod
    def _row_to_red_flag(r: tuple[Any, ...]) -> RedFlagItem:
        return RedFlagItem(
            flag_id=str(r[0]),
            id_contrato=str(r[1]),
            entity_id_contratista=str(r[2]),
            nombre_entidad=str(r[3]),
            nombre_contratista=str(r[4]),
            departamento=str(r[5]),
            valor_total=format_decimal(r[6]),
            rule_id=str(r[7]),
            rule_name=str(r[8]),
            legal_basis=str(r[9]),
            severity=str(r[10]),
            risk_points=int(r[11]),
            metric_value=format_decimal(r[12]),
            threshold_value=format_decimal(r[13]),
            explanation=str(r[14]),
            rule_sql_hash=str(r[15]),
            dataset_version=str(r[16]),
            cutoff_date=format_iso_date(r[17]),
            lineage_hash=str(r[18]),
        )

    # ------------------------------------------------------------------
    # Modo Colombia v2 Analytical Methods
    # ------------------------------------------------------------------

    @staticmethod
    def _dec(value: Any) -> Decimal:
        if value is None:
            return Decimal("0.00")
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value).strip())

    @staticmethod
    def _clamp_pct(value: Decimal) -> Decimal:
        if value < Decimal("0.00"):
            return Decimal("0.00")
        if value > Decimal("100.00"):
            return Decimal("100.00")
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @staticmethod
    def _pct(numerator: Decimal | int, denominator: Decimal | int) -> Decimal:
        den = Decimal(str(denominator))
        if den <= Decimal("0"):
            return Decimal("0.00")
        num = Decimal(str(numerator))
        return ((num * Decimal("100")) / den).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _compute_base_procurement_rows(
        self,
        conn: duckdb.DuckDBPyConnection,
        tables: dict[str, str],
    ) -> list[dict[str, Any]]:
        """Load base buyer scores from gold_procurement_scores or compute cleanly from Gold."""
        if "gold_procurement_scores" in tables:
            t_scores = tables["gold_procurement_scores"]
            existing = conn.execute(
                f"""
                SELECT
                    nit_entidad_norm,
                    nombre_entidad,
                    codigo_divipola,
                    departamento,
                    municipio,
                    total_contratos,
                    valor_total_cop,
                    transparency_score,
                    integrity_score,
                    good_procurement_score,
                    pct_complete_fields,
                    pct_valid_dian_dv,
                    pct_open_competition,
                    pct_multi_bidder,
                    rf001_rate_pct,
                    rf002_rate_pct,
                    rf003_rate_pct,
                    rf004_rate_pct,
                    rf005_rate_pct
                FROM {t_scores}
                ORDER BY nit_entidad_norm ASC
                """
            ).fetchall()
            if existing:
                return [
                    {
                        "nit_entidad_norm": str(r[0]),
                        "nombre_entidad": str(r[1]),
                        "codigo_divipola": str(r[2]),
                        "departamento": str(r[3]),
                        "municipio": str(r[4]),
                        "total_contratos": int(r[5]),
                        "valor_total_cop": self._dec(r[6]),
                        "transparency_score": self._dec(r[7]),
                        "pct_complete_fields": self._dec(r[10]),
                        "pct_valid_dian_dv": self._dec(r[11]),
                        "pct_open_competition": self._dec(r[12]),
                        "pct_multi_bidder": self._dec(r[13]),
                        "rf001_rate_pct": self._dec(r[14]),
                        "rf002_rate_pct": self._dec(r[15]),
                        "rf003_rate_pct": self._dec(r[16]),
                        "rf004_rate_pct": self._dec(r[17]),
                        "rf005_rate_pct": self._dec(r[18]),
                    }
                    for r in existing
                ]

        t_contracts = self._require_table(tables, "gold_contracts")
        t_flags = self._require_table(tables, "gold_red_flags")
        t_entities = self._require_table(tables, "gold_resolved_entities")

        rows = conn.execute(
            f"""
            WITH valid_nits AS (
                SELECT nit_canonical, BOOL_OR(COALESCE(dv_valido, FALSE)) AS dv_ok
                FROM {t_entities}
                GROUP BY nit_canonical
            ),
            buyer_rf AS (
                SELECT
                    c.nit_entidad_norm,
                    COUNT(DISTINCT CASE WHEN UPPER(rf.rule_id) = 'RF-001' THEN rf.id_contrato END)::INTEGER AS rf1,
                    COUNT(DISTINCT CASE WHEN UPPER(rf.rule_id) = 'RF-002' THEN rf.id_contrato END)::INTEGER AS rf2,
                    COUNT(DISTINCT CASE WHEN UPPER(rf.rule_id) = 'RF-003' THEN rf.id_contrato END)::INTEGER AS rf3,
                    COUNT(DISTINCT CASE WHEN UPPER(rf.rule_id) = 'RF-004' THEN rf.id_contrato END)::INTEGER AS rf4,
                    COUNT(DISTINCT CASE WHEN UPPER(rf.rule_id) = 'RF-005' THEN rf.id_contrato END)::INTEGER AS rf5
                FROM {t_flags} rf
                JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                GROUP BY c.nit_entidad_norm
            )
            SELECT
                c.nit_entidad_norm,
                MAX(c.nombre_entidad) AS nombre_entidad,
                MAX(c.codigo_divipola) AS codigo_divipola,
                MAX(c.departamento) AS departamento,
                MAX(c.municipio) AS municipio,
                COUNT(*)::INTEGER AS total_contratos,
                COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS valor_total_cop,
                SUM(
                    CASE
                        WHEN COALESCE(c.id_proceso, '') <> ''
                         AND COALESCE(c.codigo_divipola, '') <> ''
                         AND COALESCE(c.codigo_unspsc, '') <> ''
                         AND COALESCE(c.objeto_contrato, '') <> ''
                         AND c.fecha_publicacion IS NOT NULL
                         AND c.fecha_firma IS NOT NULL
                         AND COALESCE(c.presupuesto_oficial, 0) > 0
                        THEN 1 ELSE 0
                    END
                )::INTEGER AS complete_cnt,
                SUM(
                    CASE WHEN COALESCE(vn.dv_ok, TRUE) THEN 1 ELSE 0 END
                )::INTEGER AS valid_dv_cnt,
                SUM(
                    CASE WHEN LOWER(c.modalidad_contratacion) NOT LIKE '%directa%' THEN 1 ELSE 0 END
                )::INTEGER AS open_comp_cnt,
                SUM(
                    CASE WHEN COALESCE(c.numero_oferentes, 0) > 1 THEN 1 ELSE 0 END
                )::INTEGER AS multi_bidder_cnt,
                COALESCE(MAX(br.rf1), 0)::INTEGER AS rf1,
                COALESCE(MAX(br.rf2), 0)::INTEGER AS rf2,
                COALESCE(MAX(br.rf3), 0)::INTEGER AS rf3,
                COALESCE(MAX(br.rf4), 0)::INTEGER AS rf4,
                COALESCE(MAX(br.rf5), 0)::INTEGER AS rf5
            FROM {t_contracts} c
            LEFT JOIN valid_nits vn ON vn.nit_canonical = c.nit_contratista_norm
            LEFT JOIN buyer_rf br ON br.nit_entidad_norm = c.nit_entidad_norm
            GROUP BY c.nit_entidad_norm
            ORDER BY c.nit_entidad_norm ASC
            """
        ).fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            total = int(r[5])
            pct_complete = self._pct(int(r[7]), total)
            pct_dv = self._pct(int(r[8]), total)
            pct_open = self._pct(int(r[9]), total)
            pct_multi = self._pct(int(r[10]), total)
            transparency = self._clamp_pct(
                Decimal("0.35") * pct_complete
                + Decimal("0.20") * pct_dv
                + Decimal("0.25") * pct_open
                + Decimal("0.20") * pct_multi
            )
            results.append(
                {
                    "nit_entidad_norm": str(r[0]),
                    "nombre_entidad": str(r[1]),
                    "codigo_divipola": str(r[2]),
                    "departamento": str(r[3]),
                    "municipio": str(r[4]),
                    "total_contratos": total,
                    "valor_total_cop": self._dec(r[6]),
                    "transparency_score": transparency,
                    "pct_complete_fields": pct_complete,
                    "pct_valid_dian_dv": pct_dv,
                    "pct_open_competition": pct_open,
                    "pct_multi_bidder": pct_multi,
                    "rf001_rate_pct": self._pct(int(r[11]), total),
                    "rf002_rate_pct": self._pct(int(r[12]), total),
                    "rf003_rate_pct": self._pct(int(r[13]), total),
                    "rf004_rate_pct": self._pct(int(r[14]), total),
                    "rf005_rate_pct": self._pct(int(r[15]), total),
                }
            )
        return results

    def _score_procurement_items(
        self,
        base_rows: list[dict[str, Any]],
        *,
        w_transparency: float = 50.0,
        w_integrity: float = 50.0,
        w_rf001: float = 1.0,
        w_rf002: float = 1.5,
        w_rf003: float = 1.0,
        w_rf004: float = 2.0,
        w_rf005: float = 1.0,
    ) -> list[GoodProcurementItem]:
        d_wt = Decimal(str(w_transparency))
        d_wi = Decimal(str(w_integrity))
        d_w1 = Decimal(str(w_rf001))
        d_w2 = Decimal(str(w_rf002))
        d_w3 = Decimal(str(w_rf003))
        d_w4 = Decimal(str(w_rf004))
        d_w5 = Decimal(str(w_rf005))
        w_sum = d_wt + d_wi

        scored: list[tuple[Decimal, Decimal, GoodProcurementItem]] = []
        for row in base_rows:
            rf1 = row["rf001_rate_pct"]
            rf2 = row["rf002_rate_pct"]
            rf3 = row["rf003_rate_pct"]
            rf4 = row["rf004_rate_pct"]
            rf5 = row["rf005_rate_pct"]
            penalty = (
                rf1 * d_w1 + rf2 * d_w2 + rf3 * d_w3 + rf4 * d_w4 + rf5 * d_w5
            ) * Decimal("0.45")
            integrity = self._clamp_pct(Decimal("100.00") - penalty)
            transparency = self._clamp_pct(row["transparency_score"])
            if w_sum > Decimal("0"):
                combined = self._clamp_pct((transparency * d_wt + integrity * d_wi) / w_sum)
            else:
                combined = Decimal("0.00")

            item = GoodProcurementItem(
                nit_entidad_norm=row["nit_entidad_norm"],
                nombre_entidad=row["nombre_entidad"],
                codigo_divipola=row["codigo_divipola"],
                departamento=row["departamento"],
                municipio=row["municipio"],
                total_contratos=row["total_contratos"],
                valor_total_cop=format_decimal(row["valor_total_cop"]),
                transparency_score=format_decimal(transparency),
                integrity_score=format_decimal(integrity),
                good_procurement_score=format_decimal(combined),
                pct_complete_fields=format_decimal(row["pct_complete_fields"]),
                pct_valid_dian_dv=format_decimal(row["pct_valid_dian_dv"]),
                pct_open_competition=format_decimal(row["pct_open_competition"]),
                pct_multi_bidder=format_decimal(row["pct_multi_bidder"]),
                rf001_rate_pct=format_decimal(rf1),
                rf002_rate_pct=format_decimal(rf2),
                rf003_rate_pct=format_decimal(rf3),
                rf004_rate_pct=format_decimal(rf4),
                rf005_rate_pct=format_decimal(rf5),
            )
            scored.append((combined, row["valor_total_cop"], item))

        scored.sort(key=lambda t: (-t[0], -t[1], t[2].nit_entidad_norm))
        return [t[2] for t in scored]

    def get_good_procurement_scores(
        self,
        *,
        w_transparency: float = 50.0,
        w_integrity: float = 50.0,
        w_rf001: float = 1.0,
        w_rf002: float = 1.5,
        w_rf003: float = 1.0,
        w_rf004: float = 2.0,
        w_rf005: float = 1.0,
    ) -> GoodProcurementResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            meta = conn.execute(
                f"SELECT COALESCE(MAX(dataset_version), 'unknown'), MAX(cutoff_date) FROM {t_contracts}"
            ).fetchone()
            dataset_version = str(meta[0]) if meta else "unknown"
            cutoff_date = format_iso_date(meta[1]) if meta else ""

            base_rows = self._compute_base_procurement_rows(conn, tables)
            buyers = self._score_procurement_items(
                base_rows,
                w_transparency=w_transparency,
                w_integrity=w_integrity,
                w_rf001=w_rf001,
                w_rf002=w_rf002,
                w_rf003=w_rf003,
                w_rf004=w_rf004,
                w_rf005=w_rf005,
            )

            count = Decimal(len(buyers))
            if count > Decimal("0"):
                avg_t = sum((Decimal(b.transparency_score) for b in buyers), Decimal("0.00")) / count
                avg_i = sum((Decimal(b.integrity_score) for b in buyers), Decimal("0.00")) / count
                avg_g = sum((Decimal(b.good_procurement_score) for b in buyers), Decimal("0.00")) / count
            else:
                avg_t = avg_i = avg_g = Decimal("0.00")

            return GoodProcurementResponse(
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
                weights={
                    "w_transparency": float(w_transparency),
                    "w_integrity": float(w_integrity),
                    "w_rf001": float(w_rf001),
                    "w_rf002": float(w_rf002),
                    "w_rf003": float(w_rf003),
                    "w_rf004": float(w_rf004),
                    "w_rf005": float(w_rf005),
                },
                avg_transparency_score=format_decimal(avg_t),
                avg_integrity_score=format_decimal(avg_i),
                avg_good_procurement_score=format_decimal(avg_g),
                buyers=buyers,
            )

    def get_spending_explorer(
        self,
        *,
        dimension: str = "sector",
        departamento: str | None = None,
        sector: str | None = None,
    ) -> SpendingExplorerResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")

            meta = conn.execute(
                f"SELECT COALESCE(MAX(dataset_version), 'unknown'), MAX(cutoff_date) FROM {t_contracts}"
            ).fetchone()
            dataset_version = str(meta[0]) if meta else "unknown"
            cutoff_date = format_iso_date(meta[1]) if meta else ""

            where_clauses: list[str] = ["1=1"]
            params: list[Any] = []
            if departamento:
                where_clauses.append("LOWER(c.departamento) = LOWER(?)")
                params.append(departamento.strip())
            if sector:
                where_clauses.append("LOWER(COALESCE(c.sector, '')) = LOWER(?)")
                params.append(sector.strip())
            where_sql = " AND ".join(where_clauses)

            dim_map: dict[str, tuple[str, str, str]] = {
                "region": (
                    "COALESCE(NULLIF(c.region, ''), 'Sin Región')",
                    "COALESCE(NULLIF(c.region, ''), 'Sin Región')",
                    "CAST(COUNT(DISTINCT c.departamento) AS VARCHAR) || ' depto(s)'",
                ),
                "departamento": (
                    "SUBSTR(c.codigo_divipola, 1, 2)",
                    "c.departamento",
                    "COALESCE(MAX(c.region), 'Colombia')",
                ),
                "entidad": (
                    "c.nit_entidad_norm",
                    "MAX(c.nombre_entidad)",
                    "MAX(c.departamento) || ' · NIT ' || c.nit_entidad_norm",
                ),
                "sector": (
                    "COALESCE(NULLIF(c.sector, ''), 'Sin Sector')",
                    "COALESCE(NULLIF(c.sector, ''), 'Sin Sector')",
                    "CAST(COUNT(DISTINCT c.codigo_unspsc) AS VARCHAR) || ' código(s) UNSPSC'",
                ),
                "modalidad": (
                    "c.modalidad_contratacion",
                    "c.modalidad_contratacion",
                    "CAST(COUNT(DISTINCT c.nit_entidad_norm) AS VARCHAR) || ' entidad(es)'",
                ),
            }
            key_expr, label_expr, sublabel_expr = dim_map.get(dimension, dim_map["sector"])
            group_by_expr = (
                f"{key_expr}, {label_expr}" if dimension == "departamento" else key_expr
            )

            node_rows = conn.execute(
                f"""
                WITH flag_counts AS (
                    SELECT id_contrato, COUNT(*)::INTEGER AS cnt
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    {key_expr} AS node_key,
                    {label_expr} AS node_label,
                    {sublabel_expr} AS node_sublabel,
                    COUNT(*)::INTEGER AS contracts,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop,
                    COALESCE(SUM(COALESCE(fc.cnt, 0)), 0)::INTEGER AS flags_count
                FROM {t_contracts} c
                LEFT JOIN flag_counts fc ON fc.id_contrato = c.id_contrato
                WHERE {where_sql}
                GROUP BY {group_by_expr}
                ORDER BY total_value_cop DESC, node_label ASC
                """,
                params,
            ).fetchall()

            total_contracts = sum(int(r[3]) for r in node_rows)
            total_value_dec = sum((self._dec(r[4]) for r in node_rows), Decimal("0.00"))

            nodes: list[SpendingNode] = []
            for r in node_rows:
                val = self._dec(r[4])
                share = self._pct(val, total_value_dec)
                nodes.append(
                    SpendingNode(
                        key=str(r[0]),
                        label=str(r[1]),
                        sublabel=str(r[2] or ""),
                        contracts=int(r[3]),
                        total_value_cop=format_decimal(val),
                        share_pct=format_decimal(share),
                        flags_count=int(r[5]),
                    )
                )

            # Buyer good procurement scores indexed by department for map scoring
            base_proc = self._compute_base_procurement_rows(conn, tables)
            scored_buyers = self._score_procurement_items(base_proc)
            dept_scores: dict[str, list[Decimal]] = {}
            for b in scored_buyers:
                dept_scores.setdefault(b.departamento, []).append(
                    Decimal(b.good_procurement_score)
                )

            map_where = "1=1"
            map_params: list[Any] = []
            if sector:
                map_where = "LOWER(COALESCE(c.sector, '')) = LOWER(?)"
                map_params.append(sector.strip())

            dept_rows = conn.execute(
                f"""
                WITH flag_counts AS (
                    SELECT id_contrato, COUNT(*)::INTEGER AS cnt
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    SUBSTR(c.codigo_divipola, 1, 2) AS codigo_departamento,
                    c.departamento,
                    COALESCE(MAX(c.region), 'Colombia') AS region,
                    COUNT(*)::INTEGER AS contracts,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop,
                    COALESCE(SUM(COALESCE(fc.cnt, 0)), 0)::INTEGER AS flags_count
                FROM {t_contracts} c
                LEFT JOIN flag_counts fc ON fc.id_contrato = c.id_contrato
                WHERE {map_where}
                GROUP BY SUBSTR(c.codigo_divipola, 1, 2), c.departamento
                ORDER BY total_value_cop DESC, codigo_departamento ASC
                """,
                map_params,
            ).fetchall()

            map_departments: list[DepartmentMapMetric] = []
            for r in dept_rows:
                dept_name = str(r[1])
                scores_list = dept_scores.get(dept_name, [])
                if scores_list:
                    avg_gps = sum(scores_list, Decimal("0.00")) / Decimal(len(scores_list))
                else:
                    avg_gps = Decimal("0.00")
                map_departments.append(
                    DepartmentMapMetric(
                        codigo_departamento=str(r[0]),
                        departamento=dept_name,
                        region=str(r[2]),
                        contracts=int(r[3]),
                        total_value_cop=format_decimal(r[4]),
                        flags_count=int(r[5]),
                        good_procurement_score=format_decimal(avg_gps),
                    )
                )

            return SpendingExplorerResponse(
                dimension=dimension,
                total_value_cop=format_decimal(total_value_dec),
                total_contracts=total_contracts,
                nodes=nodes,
                map_departments=map_departments,
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
            )

    def get_markets_analysis(self) -> MarketsAnalysisResponse:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_entities = self._require_table(tables, "gold_resolved_entities")

            meta = conn.execute(
                f"SELECT COALESCE(MAX(dataset_version), 'unknown'), MAX(cutoff_date) FROM {t_contracts}"
            ).fetchone()
            dataset_version = str(meta[0]) if meta else "unknown"
            cutoff_date = format_iso_date(meta[1]) if meta else ""

            sectors: list[MarketSectorItem] = []

            if "gold_market_concentration" in tables:
                t_mkt = tables["gold_market_concentration"]
                rows = conn.execute(
                    f"""
                    SELECT
                        codigo_unspsc,
                        descripcion_unspsc,
                        sector,
                        total_contratos,
                        unique_buyers,
                        unique_suppliers,
                        valor_total_cop,
                        hhi_index,
                        hhi_tier,
                        top4_share_pct,
                        single_bidder_pct,
                        direct_contracting_pct,
                        consortium_share_pct,
                        avg_good_procurement_score,
                        COALESCE(top_supplier_entity_id, ''),
                        COALESCE(top_supplier_name, '')
                    FROM {t_mkt}
                    ORDER BY hhi_index DESC, valor_total_cop DESC, codigo_unspsc ASC
                    """
                ).fetchall()
                for r in rows:
                    sectors.append(
                        MarketSectorItem(
                            codigo_unspsc=str(r[0]),
                            descripcion_unspsc=str(r[1]),
                            sector=str(r[2]),
                            total_contratos=int(r[3]),
                            unique_buyers=int(r[4]),
                            unique_suppliers=int(r[5]),
                            valor_total_cop=format_decimal(r[6]),
                            hhi_index=format_decimal(r[7]),
                            hhi_tier=str(r[8]),
                            top4_share_pct=format_decimal(r[9]),
                            single_bidder_pct=format_decimal(r[10]),
                            direct_contracting_pct=format_decimal(r[11]),
                            consortium_share_pct=format_decimal(r[12]),
                            avg_good_procurement_score=format_decimal(r[13]),
                            top_supplier_entity_id=str(r[14]),
                            top_supplier_name=str(r[15]),
                        )
                    )

            if not sectors:
                # Compute cleanly on the fly from gold_contracts + gold_resolved_entities
                base_proc = self._compute_base_procurement_rows(conn, tables)
                buyer_gps_map = {
                    b.nit_entidad_norm: Decimal(b.good_procurement_score)
                    for b in self._score_procurement_items(base_proc)
                }

                ent_rows = conn.execute(
                    f"""
                    SELECT nit_canonical, entity_id, canonical_name
                    FROM {t_entities}
                    ORDER BY CASE WHEN entity_type IN ('SUPPLIER', 'CONSORTIUM_UT') THEN 0 ELSE 1 END, entity_id ASC
                    """
                ).fetchall()
                nit_to_entity: dict[str, tuple[str, str]] = {}
                for er in ent_rows:
                    nit_key = str(er[0])
                    if nit_key not in nit_to_entity:
                        nit_to_entity[nit_key] = (str(er[1]), str(er[2]))

                contract_rows = conn.execute(
                    f"""
                    SELECT
                        codigo_unspsc,
                        COALESCE(descripcion_unspsc, codigo_unspsc),
                        COALESCE(NULLIF(sector, ''), 'Sin Sector'),
                        nit_entidad_norm,
                        nit_contratista_norm,
                        nombre_contratista,
                        COALESCE(es_consorcio_ut, FALSE),
                        modalidad_contratacion,
                        COALESCE(numero_oferentes, 1),
                        valor_total
                    FROM {t_contracts}
                    """
                ).fetchall()

                grouped: dict[str, list[tuple[Any, ...]]] = {}
                for cr in contract_rows:
                    grouped.setdefault(str(cr[0]), []).append(cr)

                for unspsc, items in grouped.items():
                    desc = str(items[0][1])
                    sector_name = str(items[0][2])
                    total_c = len(items)
                    buyers_set = {str(x[3]) for x in items}
                    suppliers_val: dict[str, Decimal] = {}
                    suppliers_name: dict[str, str] = {}
                    total_val = Decimal("0.00")
                    single_bidder = 0
                    direct_cnt = 0
                    consortium_val = Decimal("0.00")

                    for x in items:
                        val = self._dec(x[9])
                        total_val += val
                        sup_nit = str(x[4])
                        suppliers_val[sup_nit] = suppliers_val.get(sup_nit, Decimal("0.00")) + val
                        suppliers_name.setdefault(sup_nit, str(x[5]))
                        if int(x[8]) <= 1:
                            single_bidder += 1
                        if "directa" in str(x[7]).lower():
                            direct_cnt += 1
                        if bool(x[6]):
                            consortium_val += val

                    sorted_sups = sorted(
                        suppliers_val.items(), key=lambda kv: (-kv[1], kv[0])
                    )
                    shares: list[Decimal] = []
                    for _, sval in sorted_sups:
                        if total_val > Decimal("0"):
                            shares.append((sval * Decimal("100")) / total_val)
                        else:
                            shares.append(Decimal("0.00"))

                    hhi = sum((s * s for s in shares), Decimal("0.00")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    if hhi >= Decimal("2500.00"):
                        hhi_tier = "HIGH_CONCENTRATION"
                    elif hhi >= Decimal("1500.00"):
                        hhi_tier = "MODERATE_CONCENTRATION"
                    else:
                        hhi_tier = "COMPETITIVE"

                    top4 = self._clamp_pct(sum(shares[:4], Decimal("0.00")))
                    top_nit = sorted_sups[0][0] if sorted_sups else ""
                    top_ent_id, top_ent_name = nit_to_entity.get(
                        top_nit,
                        (f"SUP-{top_nit}", suppliers_name.get(top_nit, "")),
                    )
                    gps_vals = [buyer_gps_map.get(b, Decimal("0.00")) for b in buyers_set]
                    avg_gps = (
                        sum(gps_vals, Decimal("0.00")) / Decimal(len(gps_vals))
                        if gps_vals
                        else Decimal("0.00")
                    )

                    sectors.append(
                        MarketSectorItem(
                            codigo_unspsc=unspsc,
                            descripcion_unspsc=desc,
                            sector=sector_name,
                            total_contratos=total_c,
                            unique_buyers=len(buyers_set),
                            unique_suppliers=len(suppliers_val),
                            valor_total_cop=format_decimal(total_val),
                            hhi_index=format_decimal(hhi),
                            hhi_tier=hhi_tier,
                            top4_share_pct=format_decimal(top4),
                            single_bidder_pct=format_decimal(self._pct(single_bidder, total_c)),
                            direct_contracting_pct=format_decimal(self._pct(direct_cnt, total_c)),
                            consortium_share_pct=format_decimal(
                                self._pct(consortium_val, total_val)
                            ),
                            avg_good_procurement_score=format_decimal(avg_gps),
                            top_supplier_entity_id=top_ent_id,
                            top_supplier_name=top_ent_name,
                        )
                    )

                sectors.sort(
                    key=lambda s: (
                        -Decimal(s.hhi_index),
                        -Decimal(s.valor_total_cop),
                        s.codigo_unspsc,
                    )
                )

            cnt = Decimal(len(sectors))
            if cnt > Decimal("0"):
                avg_hhi = sum((Decimal(s.hhi_index) for s in sectors), Decimal("0.00")) / cnt
                avg_sb = sum((Decimal(s.single_bidder_pct) for s in sectors), Decimal("0.00")) / cnt
                avg_dc = (
                    sum((Decimal(s.direct_contracting_pct) for s in sectors), Decimal("0.00")) / cnt
                )
            else:
                avg_hhi = avg_sb = avg_dc = Decimal("0.00")

            return MarketsAnalysisResponse(
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
                avg_hhi=format_decimal(avg_hhi),
                avg_single_bidder_pct=format_decimal(avg_sb),
                avg_direct_contracting_pct=format_decimal(avg_dc),
                sectors=sectors,
            )

    def get_buyer_profile(self, nit_entidad: str) -> BuyerProfileResponse | None:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_flags = self._require_table(tables, "gold_red_flags")
            t_entities = self._require_table(tables, "gold_resolved_entities")

            lookup = nit_entidad.strip()
            target_nit = lookup

            # Allow lookup by entity_id if caller passes ENT-BUYER-*
            ent_match = conn.execute(
                f"""
                SELECT nit_canonical
                FROM {t_entities}
                WHERE entity_id = ? AND entity_type = 'BUYER'
                LIMIT 1
                """,
                [lookup],
            ).fetchone()
            if ent_match:
                target_nit = str(ent_match[0])

            agg = conn.execute(
                f"""
                SELECT
                    nit_entidad_norm,
                    MAX(nombre_entidad),
                    MAX(codigo_divipola),
                    MAX(departamento),
                    MAX(municipio),
                    COUNT(*)::INTEGER,
                    COALESCE(SUM(valor_total), CAST(0.00 AS DECIMAL(18,2))),
                    COALESCE(SUM(valor_adiciones), CAST(0.00 AS DECIMAL(18,2))),
                    SUM(CASE WHEN LOWER(modalidad_contratacion) LIKE '%directa%' THEN 1 ELSE 0 END)::INTEGER
                FROM {t_contracts}
                WHERE nit_entidad_norm = ?
                GROUP BY nit_entidad_norm
                """,
                [target_nit],
            ).fetchone()

            if agg is None:
                return None

            resolved_nit = str(agg[0])
            total_c = int(agg[5])
            pct_direct = self._pct(int(agg[8]), total_c)

            base_proc = self._compute_base_procurement_rows(conn, tables)
            scored_map = {
                b.nit_entidad_norm: b for b in self._score_procurement_items(base_proc)
            }
            buyer_score = scored_map.get(resolved_nit)
            t_score = buyer_score.transparency_score if buyer_score else "0.00"
            i_score = buyer_score.integrity_score if buyer_score else "0.00"
            g_score = buyer_score.good_procurement_score if buyer_score else "0.00"

            top_sup_rows = conn.execute(
                f"""
                WITH sup_ent AS (
                    SELECT
                        nit_canonical,
                        MIN(entity_id) AS entity_id,
                        MIN(canonical_name) AS canonical_name
                    FROM {t_entities}
                    WHERE entity_type IN ('SUPPLIER', 'CONSORTIUM_UT')
                    GROUP BY nit_canonical
                )
                SELECT
                    COALESCE(se.entity_id, 'SUP-' || c.nit_contratista_norm) AS entity_id,
                    COALESCE(se.canonical_name, MAX(c.nombre_contratista)) AS canonical_name,
                    COUNT(*)::INTEGER AS contracts,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2))) AS total_value_cop
                FROM {t_contracts} c
                LEFT JOIN sup_ent se ON se.nit_canonical = c.nit_contratista_norm
                WHERE c.nit_entidad_norm = ?
                GROUP BY c.nit_contratista_norm, se.entity_id, se.canonical_name
                ORDER BY total_value_cop DESC, contracts DESC
                LIMIT 10
                """,
                [resolved_nit],
            ).fetchall()

            mod_rows = conn.execute(
                f"""
                SELECT
                    modalidad_contratacion,
                    COUNT(*)::INTEGER,
                    COALESCE(SUM(valor_total), CAST(0.00 AS DECIMAL(18,2)))
                FROM {t_contracts}
                WHERE nit_entidad_norm = ?
                GROUP BY modalidad_contratacion
                ORDER BY 3 DESC, 1 ASC
                """,
                [resolved_nit],
            ).fetchall()

            month_rows = conn.execute(
                f"""
                SELECT
                    STRFTIME(fecha_firma, '%Y-%m') AS month,
                    COUNT(*)::INTEGER,
                    COALESCE(SUM(valor_total), CAST(0.00 AS DECIMAL(18,2)))
                FROM {t_contracts}
                WHERE nit_entidad_norm = ? AND fecha_firma IS NOT NULL
                GROUP BY STRFTIME(fecha_firma, '%Y-%m')
                ORDER BY month ASC
                """,
                [resolved_nit],
            ).fetchall()

            recent_rows = conn.execute(
                f"""
                WITH flag_agg AS (
                    SELECT
                        id_contrato,
                        COUNT(*)::INTEGER AS flags_count,
                        CASE MAX({SEVERITY_CASE_SQL.format(col='severity')})
                            WHEN 4 THEN 'CRITICAL'
                            WHEN 3 THEN 'HIGH'
                            WHEN 2 THEN 'MEDIUM'
                            WHEN 1 THEN 'LOW'
                            ELSE 'NONE'
                        END AS max_severity
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    c.id_contrato, c.ocid, c.source_dataset, c.nombre_entidad, c.nit_entidad_norm,
                    c.codigo_divipola, c.departamento, c.municipio, c.nombre_contratista,
                    c.nit_contratista_norm, c.es_consorcio_ut, c.codigo_unspsc,
                    COALESCE(c.descripcion_unspsc, ''), c.modalidad_contratacion,
                    COALESCE(c.tipo_contrato, ''), c.estado_contrato, c.objeto_contrato,
                    c.fecha_firma, c.valor_contrato, c.valor_adiciones, c.valor_total,
                    COALESCE(fa.flags_count, 0), COALESCE(fa.max_severity, 'NONE'),
                    c.dataset_version, c.cutoff_date, c.lineage_hash
                FROM {t_contracts} c
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                WHERE c.nit_entidad_norm = ?
                ORDER BY c.fecha_firma DESC, c.valor_total DESC
                LIMIT 15
                """,
                [resolved_nit],
            ).fetchall()

            flag_rows = conn.execute(
                f"""
                SELECT
                    rf.flag_id, rf.id_contrato, COALESCE(rf.entity_id_contratista, ''),
                    c.nombre_entidad, c.nombre_contratista, c.departamento, c.valor_total,
                    rf.rule_id, rf.rule_name, rf.legal_basis, rf.severity, rf.risk_points,
                    rf.metric_value, rf.threshold_value, rf.explanation, rf.rule_sql_hash,
                    rf.dataset_version, rf.cutoff_date, rf.lineage_hash
                FROM {t_flags} rf
                JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                WHERE c.nit_entidad_norm = ?
                ORDER BY {SEVERITY_CASE_SQL.format(col='rf.severity')} DESC, rf.risk_points DESC, rf.flag_id ASC
                LIMIT 50
                """,
                [resolved_nit],
            ).fetchall()

            return BuyerProfileResponse(
                nit_entidad_norm=resolved_nit,
                nombre_entidad=str(agg[1]),
                codigo_divipola=str(agg[2]),
                departamento=str(agg[3]),
                municipio=str(agg[4]),
                total_contratos=total_c,
                valor_total_cop=format_decimal(agg[6]),
                valor_adiciones_cop=format_decimal(agg[7]),
                pct_contratacion_directa=format_decimal(pct_direct),
                transparency_score=t_score,
                integrity_score=i_score,
                good_procurement_score=g_score,
                top_suppliers=[
                    BuyerTopSupplier(
                        entity_id=str(r[0]),
                        canonical_name=str(r[1]),
                        contracts=int(r[2]),
                        total_value_cop=format_decimal(r[3]),
                    )
                    for r in top_sup_rows
                ],
                by_modality=[
                    ModalitySummary(
                        modalidad=str(r[0]),
                        contracts=int(r[1]),
                        total_value_cop=format_decimal(r[2]),
                    )
                    for r in mod_rows
                ],
                monthly_spend=[
                    MonthlySpendPoint(
                        month=str(r[0]),
                        contracts=int(r[1]),
                        total_value_cop=format_decimal(r[2]),
                    )
                    for r in month_rows
                ],
                recent_contracts=[self._row_to_contract_summary(r) for r in recent_rows],
                red_flags=[self._row_to_red_flag(r) for r in flag_rows],
            )

    def get_supplier_profile(self, entity_id: str) -> SupplierProfileResponse | None:
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_entities = self._require_table(tables, "gold_resolved_entities")
            t_scores = self._require_table(tables, "gold_entity_risk_scores")
            t_contracts = self._require_table(tables, "gold_contracts")
            t_ut = self._require_table(tables, "gold_ut_memberships")
            t_flags = self._require_table(tables, "gold_red_flags")

            lookup = entity_id.strip()
            ent = conn.execute(
                f"""
                SELECT
                    e.entity_id,
                    e.nit_canonical,
                    COALESCE(e.dv_valido, FALSE),
                    e.canonical_name,
                    e.entity_type,
                    e.aliases_json,
                    e.raw_nits_json,
                    COALESCE(e.tiene_sancion_paco, FALSE),
                    COALESCE(e.total_contratos, 0),
                    e.valor_total_cop,
                    COALESCE(s.risk_score, 0),
                    COALESCE(s.risk_tier, 'LOW'),
                    COALESCE(s.total_flags, 0)
                FROM {t_entities} e
                LEFT JOIN {t_scores} s ON s.entity_id = e.entity_id
                WHERE e.entity_id = ? OR e.nit_canonical = ?
                ORDER BY
                    CASE WHEN e.entity_id = ? THEN 0 ELSE 1 END,
                    CASE WHEN e.entity_type IN ('SUPPLIER', 'CONSORTIUM_UT') THEN 0 ELSE 1 END
                LIMIT 1
                """,
                [lookup, lookup, lookup],
            ).fetchone()

            if ent is None:
                return None

            resolved_id = str(ent[0])
            nit_canonical = str(ent[1])

            ut_rows = conn.execute(
                f"""
                SELECT
                    id_contrato,
                    consortium_entity_id,
                    consortium_name,
                    member_entity_id,
                    member_name,
                    porcentaje_participacion,
                    valor_participacion_cop
                FROM {t_ut}
                WHERE member_entity_id = ? OR consortium_entity_id = ?
                ORDER BY valor_participacion_cop DESC, id_contrato ASC
                """,
                [resolved_id, resolved_id],
            ).fetchall()

            contract_rows = conn.execute(
                f"""
                WITH entity_contract_ids AS (
                    SELECT id_contrato FROM {t_contracts} WHERE nit_contratista_norm = ?
                    UNION
                    SELECT id_contrato FROM {t_ut}
                    WHERE member_entity_id = ? OR consortium_entity_id = ?
                ),
                flag_agg AS (
                    SELECT
                        id_contrato,
                        COUNT(*)::INTEGER AS flags_count,
                        CASE MAX({SEVERITY_CASE_SQL.format(col='severity')})
                            WHEN 4 THEN 'CRITICAL'
                            WHEN 3 THEN 'HIGH'
                            WHEN 2 THEN 'MEDIUM'
                            WHEN 1 THEN 'LOW'
                            ELSE 'NONE'
                        END AS max_severity
                    FROM {t_flags}
                    GROUP BY id_contrato
                )
                SELECT
                    c.id_contrato, c.ocid, c.source_dataset, c.nombre_entidad, c.nit_entidad_norm,
                    c.codigo_divipola, c.departamento, c.municipio, c.nombre_contratista,
                    c.nit_contratista_norm, c.es_consorcio_ut, c.codigo_unspsc,
                    COALESCE(c.descripcion_unspsc, ''), c.modalidad_contratacion,
                    COALESCE(c.tipo_contrato, ''), c.estado_contrato, c.objeto_contrato,
                    c.fecha_firma, c.valor_contrato, c.valor_adiciones, c.valor_total,
                    COALESCE(fa.flags_count, 0), COALESCE(fa.max_severity, 'NONE'),
                    c.dataset_version, c.cutoff_date, c.lineage_hash
                FROM {t_contracts} c
                JOIN entity_contract_ids eci ON eci.id_contrato = c.id_contrato
                LEFT JOIN flag_agg fa ON fa.id_contrato = c.id_contrato
                ORDER BY c.valor_total DESC, c.fecha_firma DESC
                LIMIT 30
                """,
                [nit_canonical, resolved_id, resolved_id],
            ).fetchall()

            buyer_rows = conn.execute(
                f"""
                WITH entity_contract_ids AS (
                    SELECT id_contrato FROM {t_contracts} WHERE nit_contratista_norm = ?
                    UNION
                    SELECT id_contrato FROM {t_ut}
                    WHERE member_entity_id = ? OR consortium_entity_id = ?
                )
                SELECT
                    c.nit_entidad_norm,
                    MAX(c.nombre_entidad),
                    MAX(c.departamento),
                    COUNT(*)::INTEGER,
                    COALESCE(SUM(c.valor_total), CAST(0.00 AS DECIMAL(18,2)))
                FROM {t_contracts} c
                JOIN entity_contract_ids eci ON eci.id_contrato = c.id_contrato
                GROUP BY c.nit_entidad_norm
                ORDER BY 5 DESC, 4 DESC
                LIMIT 10
                """,
                [nit_canonical, resolved_id, resolved_id],
            ).fetchall()

            flag_rows = conn.execute(
                f"""
                WITH entity_contract_ids AS (
                    SELECT id_contrato FROM {t_contracts} WHERE nit_contratista_norm = ?
                    UNION
                    SELECT id_contrato FROM {t_ut}
                    WHERE member_entity_id = ? OR consortium_entity_id = ?
                )
                SELECT
                    rf.flag_id, rf.id_contrato, COALESCE(rf.entity_id_contratista, ''),
                    c.nombre_entidad, c.nombre_contratista, c.departamento, c.valor_total,
                    rf.rule_id, rf.rule_name, rf.legal_basis, rf.severity, rf.risk_points,
                    rf.metric_value, rf.threshold_value, rf.explanation, rf.rule_sql_hash,
                    rf.dataset_version, rf.cutoff_date, rf.lineage_hash
                FROM {t_flags} rf
                JOIN {t_contracts} c ON c.id_contrato = rf.id_contrato
                WHERE rf.entity_id_contratista = ?
                   OR rf.id_contrato IN (SELECT id_contrato FROM entity_contract_ids)
                ORDER BY {SEVERITY_CASE_SQL.format(col='rf.severity')} DESC, rf.risk_points DESC, rf.flag_id ASC
                LIMIT 50
                """,
                [nit_canonical, resolved_id, resolved_id, resolved_id],
            ).fetchall()

            return SupplierProfileResponse(
                entity_id=resolved_id,
                nit_canonical=nit_canonical,
                dv_valido=bool(ent[2]),
                canonical_name=str(ent[3]),
                entity_type=str(ent[4]),
                aliases=_parse_json_str_list(ent[5]),
                raw_nits=_parse_json_str_list(ent[6]),
                tiene_sancion_paco=bool(ent[7]),
                total_contratos=int(ent[8]),
                valor_total_cop=format_decimal(ent[9]),
                risk_score=int(ent[10]),
                risk_tier=str(ent[11]),
                total_flags=int(ent[12]),
                top_buyers=[
                    SupplierTopBuyer(
                        nit_entidad_norm=str(r[0]),
                        nombre_entidad=str(r[1]),
                        departamento=str(r[2]),
                        contracts=int(r[3]),
                        total_value_cop=format_decimal(r[4]),
                    )
                    for r in buyer_rows
                ],
                consortia_memberships=[
                    SupplierConsortiumMembership(
                        id_contrato=str(u[0]),
                        consortium_entity_id=str(u[1]),
                        consortium_name=str(u[2]),
                        member_entity_id=str(u[3]),
                        member_name=str(u[4]),
                        porcentaje_participacion=format_decimal(u[5]),
                        valor_participacion_cop=format_decimal(u[6]),
                    )
                    for u in ut_rows
                ],
                contracts=[self._row_to_contract_summary(r) for r in contract_rows],
                red_flags=[self._row_to_red_flag(r) for r in flag_rows],
            )

    def list_contract_details(
        self,
        *,
        departamento: str | None = None,
        modalidad: str | None = None,
        limit: int = 25,
    ) -> list[ContractDetail]:
        """Fetch filtered ContractDetail records for OCDS 1.1 batch packaging."""
        listing = self.list_contracts(
            departamento=departamento,
            modalidad=modalidad,
            limit=limit,
            offset=0,
        )
        details: list[ContractDetail] = []
        for item in listing.items:
            detail = self.get_contract_detail(item.id_contrato)
            if detail is not None:
                details.append(detail)
        return details

    def run_competency_question(self, question_id: str) -> CompetencyQuestionRunResponse | None:
        """Execute an auditable TED Competency Question against Gold DuckDB tables."""
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            for req in (
                "gold_contracts",
                "gold_resolved_entities",
                "gold_ut_memberships",
                "gold_red_flags",
            ):
                self._require_table(tables, req)

            meta = conn.execute(
                f"SELECT COALESCE(MAX(dataset_version), 'unknown'), MAX(cutoff_date) FROM {tables['gold_contracts']}"
            ).fetchone()
            dataset_version = str(meta[0]) if meta else "unknown"
            cutoff_date = format_iso_date(meta[1]) if meta else ""

            return execute_competency_question(
                conn,
                tables,
                question_id,
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
            )

    def get_data_quality_report(self) -> DataQualityResponse:
        """Return PPDS Data Quality report with 5 explicit business rules."""
        with self._connect() as conn:
            tables = self._resolve_tables(conn)
            t_contracts = self._require_table(tables, "gold_contracts")
            t_entities = self._require_table(tables, "gold_resolved_entities")

            meta = conn.execute(
                f"""
                SELECT
                    COALESCE(MAX(dataset_version), 'unknown'),
                    MAX(cutoff_date),
                    COUNT(*)::INTEGER
                FROM {t_contracts}
                """
            ).fetchone()
            dataset_version = str(meta[0]) if meta else "unknown"
            cutoff_date = format_iso_date(meta[1]) if meta else ""
            total_contracts = int(meta[2]) if meta and meta[2] is not None else 0

            quarantine_total = 0
            if "quarantine_contracts" in tables:
                qrow = conn.execute(
                    f"SELECT COUNT(*)::INTEGER FROM {tables['quarantine_contracts']}"
                ).fetchone()
                quarantine_total = int(qrow[0]) if qrow and qrow[0] is not None else 0

            by_source: list[DataQualityMetricItem] = []
            by_buyer: list[DataQualityMetricItem] = []
            global_score: Decimal | None = None

            if "gold_data_quality_metrics" in tables:
                t_dq = tables["gold_data_quality_metrics"]
                dq_rows = conn.execute(
                    f"""
                    SELECT
                        metric_id,
                        scope_type,
                        scope_key,
                        scope_label,
                        total_records,
                        completeness_pct,
                        valid_dian_dv_pct,
                        leading_zeros_preserved_pct,
                        exact_decimal_pct,
                        sentinel_or_null_count,
                        quarantine_count,
                        overall_quality_score
                    FROM {t_dq}
                    ORDER BY scope_type ASC, total_records DESC, scope_key ASC
                    """
                ).fetchall()
                for r in dq_rows:
                    item = DataQualityMetricItem(
                        metric_id=str(r[0]),
                        scope_type=str(r[1]),
                        scope_key=str(r[2]),
                        scope_label=str(r[3]),
                        total_records=int(r[4]),
                        completeness_pct=format_decimal(r[5]),
                        valid_dian_dv_pct=format_decimal(r[6]),
                        leading_zeros_preserved_pct=format_decimal(r[7]),
                        exact_decimal_pct=format_decimal(r[8]),
                        sentinel_or_null_count=int(r[9]),
                        quarantine_count=int(r[10]),
                        overall_quality_score=format_decimal(r[11]),
                    )
                    scope_upper = item.scope_type.upper()
                    if scope_upper == "GLOBAL":
                        global_score = Decimal(item.overall_quality_score)
                        quarantine_total = max(quarantine_total, item.quarantine_count)
                    elif scope_upper == "SOURCE":
                        by_source.append(item)
                    elif scope_upper == "BUYER":
                        by_buyer.append(item)

            # Compute exact PPDS 5 Business Rules over Gold tables
            rule_stats = conn.execute(
                f"""
                SELECT
                    COUNT(*)::INTEGER AS total_n,
                    SUM(
                        CASE
                            WHEN REGEXP_MATCHES(COALESCE(codigo_divipola, ''), '^[0-9]{{5}}$')
                             AND REGEXP_MATCHES(COALESCE(codigo_unspsc, ''), '^[0-9]{{6,10}}$')
                            THEN 1 ELSE 0
                        END
                    )::INTEGER AS lz_ok,
                    SUM(
                        CASE
                            WHEN valor_contrato >= CAST(0.00 AS DECIMAL(18,2))
                             AND valor_adiciones >= CAST(0.00 AS DECIMAL(18,2))
                             AND valor_total = valor_contrato + valor_adiciones
                            THEN 1 ELSE 0
                        END
                    )::INTEGER AS dec_ok,
                    SUM(
                        CASE
                            WHEN COALESCE(ocid, '') <> ''
                             AND COALESCE(id_proceso, '') <> ''
                             AND COALESCE(objeto_contrato, '') <> ''
                             AND fecha_publicacion IS NOT NULL
                             AND fecha_firma IS NOT NULL
                             AND COALESCE(modalidad_contratacion, '') <> ''
                            THEN 1 ELSE 0
                        END
                    )::INTEGER AS comp_ok,
                    SUM(
                        CASE
                            WHEN LENGTH(COALESCE(lineage_hash, '')) = 64
                             AND fecha_firma >= DATE '2000-01-01'
                             AND COALESCE(presupuesto_oficial, CAST(0.00 AS DECIMAL(18,2))) > CAST(0.00 AS DECIMAL(18,2))
                            THEN 1 ELSE 0
                        END
                    )::INTEGER AS trace_ok
                FROM {t_contracts}
                """
            ).fetchone()

            dv_stats = conn.execute(
                f"""
                SELECT
                    COUNT(*)::INTEGER,
                    SUM(CASE WHEN COALESCE(dv_valido, FALSE) THEN 1 ELSE 0 END)::INTEGER
                FROM {t_entities}
                """
            ).fetchone()

            total_n = int(rule_stats[0]) if rule_stats else 0
            lz_pct = self._pct(int(rule_stats[1]) if rule_stats else 0, total_n)
            dec_pct = self._pct(int(rule_stats[2]) if rule_stats else 0, total_n)
            comp_pct = self._pct(int(rule_stats[3]) if rule_stats else 0, total_n)
            trace_pct = self._pct(int(rule_stats[4]) if rule_stats else 0, total_n)
            dv_total = int(dv_stats[0]) if dv_stats else 0
            dv_pct = self._pct(int(dv_stats[1]) if dv_stats else 0, dv_total)

            if not by_source:
                src_rows = conn.execute(
                    f"""
                    WITH valid_nits AS (
                        SELECT nit_canonical, BOOL_OR(COALESCE(dv_valido, FALSE)) AS dv_ok
                        FROM {t_entities}
                        GROUP BY nit_canonical
                    )
                    SELECT
                        c.source_dataset,
                        COUNT(*)::INTEGER AS total_n,
                        SUM(
                            CASE
                                WHEN COALESCE(c.ocid, '') <> ''
                                 AND COALESCE(c.id_proceso, '') <> ''
                                 AND COALESCE(c.objeto_contrato, '') <> ''
                                 AND c.fecha_publicacion IS NOT NULL
                                 AND c.fecha_firma IS NOT NULL
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS comp_ok,
                        SUM(CASE WHEN COALESCE(vn.dv_ok, TRUE) THEN 1 ELSE 0 END)::INTEGER AS dv_ok,
                        SUM(
                            CASE
                                WHEN REGEXP_MATCHES(COALESCE(c.codigo_divipola, ''), '^[0-9]{{5}}$')
                                 AND REGEXP_MATCHES(COALESCE(c.codigo_unspsc, ''), '^[0-9]{{6,10}}$')
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS lz_ok,
                        SUM(
                            CASE
                                WHEN c.valor_contrato >= 0 AND c.valor_adiciones >= 0
                                 AND c.valor_total = c.valor_contrato + c.valor_adiciones
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS dec_ok,
                        SUM(
                            CASE
                                WHEN c.fecha_firma IS NULL OR COALESCE(c.presupuesto_oficial, 0) <= 0
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS sentinel_cnt
                    FROM {t_contracts} c
                    LEFT JOIN valid_nits vn ON vn.nit_canonical = c.nit_contratista_norm
                    GROUP BY c.source_dataset
                    ORDER BY total_n DESC, c.source_dataset ASC
                    """
                ).fetchall()
                for r in src_rows:
                    n = int(r[1])
                    c_p = self._pct(int(r[2]), n)
                    d_p = self._pct(int(r[3]), n)
                    l_p = self._pct(int(r[4]), n)
                    e_p = self._pct(int(r[5]), n)
                    ov = self._clamp_pct((c_p + d_p + l_p + e_p) / Decimal("4"))
                    src_key = str(r[0])
                    by_source.append(
                        DataQualityMetricItem(
                            metric_id=f"DQ-SRC-{src_key.upper()}",
                            scope_type="SOURCE",
                            scope_key=src_key,
                            scope_label=src_key.upper().replace("_", " "),
                            total_records=n,
                            completeness_pct=format_decimal(c_p),
                            valid_dian_dv_pct=format_decimal(d_p),
                            leading_zeros_preserved_pct=format_decimal(l_p),
                            exact_decimal_pct=format_decimal(e_p),
                            sentinel_or_null_count=int(r[6]),
                            quarantine_count=0,
                            overall_quality_score=format_decimal(ov),
                        )
                    )

            if not by_buyer:
                buyer_rows = conn.execute(
                    f"""
                    WITH valid_nits AS (
                        SELECT nit_canonical, BOOL_OR(COALESCE(dv_valido, FALSE)) AS dv_ok
                        FROM {t_entities}
                        GROUP BY nit_canonical
                    )
                    SELECT
                        c.nit_entidad_norm,
                        MAX(c.nombre_entidad),
                        COUNT(*)::INTEGER AS total_n,
                        SUM(
                            CASE
                                WHEN COALESCE(c.ocid, '') <> ''
                                 AND COALESCE(c.id_proceso, '') <> ''
                                 AND COALESCE(c.objeto_contrato, '') <> ''
                                 AND c.fecha_publicacion IS NOT NULL
                                 AND c.fecha_firma IS NOT NULL
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS comp_ok,
                        SUM(CASE WHEN COALESCE(vn.dv_ok, TRUE) THEN 1 ELSE 0 END)::INTEGER AS dv_ok,
                        SUM(
                            CASE
                                WHEN REGEXP_MATCHES(COALESCE(c.codigo_divipola, ''), '^[0-9]{{5}}$')
                                 AND REGEXP_MATCHES(COALESCE(c.codigo_unspsc, ''), '^[0-9]{{6,10}}$')
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS lz_ok,
                        SUM(
                            CASE
                                WHEN c.valor_contrato >= 0 AND c.valor_adiciones >= 0
                                 AND c.valor_total = c.valor_contrato + c.valor_adiciones
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS dec_ok,
                        SUM(
                            CASE
                                WHEN c.fecha_firma IS NULL OR COALESCE(c.presupuesto_oficial, 0) <= 0
                                THEN 1 ELSE 0
                            END
                        )::INTEGER AS sentinel_cnt
                    FROM {t_contracts} c
                    LEFT JOIN valid_nits vn ON vn.nit_canonical = c.nit_contratista_norm
                    GROUP BY c.nit_entidad_norm
                    ORDER BY total_n DESC, c.nit_entidad_norm ASC
                    LIMIT 25
                    """
                ).fetchall()
                for r in buyer_rows:
                    n = int(r[2])
                    c_p = self._pct(int(r[3]), n)
                    d_p = self._pct(int(r[4]), n)
                    l_p = self._pct(int(r[5]), n)
                    e_p = self._pct(int(r[6]), n)
                    ov = self._clamp_pct((c_p + d_p + l_p + e_p) / Decimal("4"))
                    nit_k = str(r[0])
                    by_buyer.append(
                        DataQualityMetricItem(
                            metric_id=f"DQ-BUYER-{nit_k}",
                            scope_type="BUYER",
                            scope_key=nit_k,
                            scope_label=str(r[1]),
                            total_records=n,
                            completeness_pct=format_decimal(c_p),
                            valid_dian_dv_pct=format_decimal(d_p),
                            leading_zeros_preserved_pct=format_decimal(l_p),
                            exact_decimal_pct=format_decimal(e_p),
                            sentinel_or_null_count=int(r[7]),
                            quarantine_count=0,
                            overall_quality_score=format_decimal(ov),
                        )
                    )

            def _rule_status(rate: Decimal) -> str:
                if rate >= Decimal("95.00"):
                    return "PASS"
                if rate >= Decimal("80.00"):
                    return "WARN"
                return "FAIL"

            business_rules = [
                DataQualityRuleItem(
                    rule_id="DQ-01",
                    name="Preservación de ceros iniciales DIVIPOLA y UNSPSC",
                    status=_rule_status(lz_pct),
                    pass_rate_pct=format_decimal(lz_pct),
                    description=(
                        "Verifica que todos los códigos DIVIPOLA (5 dígitos, ej. '05001') y "
                        "UNSPSC (6–10 dígitos, ej. '01010100') se conserven como texto sin truncamiento."
                    ),
                ),
                DataQualityRuleItem(
                    rule_id="DQ-02",
                    name="Validación de Dígito de Verificación DIAN (NIT)",
                    status=_rule_status(dv_pct),
                    pass_rate_pct=format_decimal(dv_pct),
                    description=(
                        "Valida el dígito de verificación DIAN módulo-11 sobre entidades y "
                        "contratistas canónicos resueltos en gold_resolved_entities."
                    ),
                ),
                DataQualityRuleItem(
                    rule_id="DQ-03",
                    name="Exactitud Financiera DECIMAL(18,2) y Coherencia Aditiva",
                    status=_rule_status(dec_pct),
                    pass_rate_pct=format_decimal(dec_pct),
                    description=(
                        "Garantiza valor_contrato >= 0, valor_adiciones >= 0 y exactitud "
                        "valor_total = valor_contrato + valor_adiciones sin punto flotante."
                    ),
                ),
                DataQualityRuleItem(
                    rule_id="DQ-04",
                    name="Completitud de Campos Obligatorios OCDS 1.1 / SECOP",
                    status=_rule_status(comp_pct),
                    pass_rate_pct=format_decimal(comp_pct),
                    description=(
                        "Audita presencia de OCID, id_proceso, objeto_contrato, fecha_publicacion, "
                        "fecha_firma y modalidad_contratacion en la capa Gold."
                    ),
                ),
                DataQualityRuleItem(
                    rule_id="DQ-05",
                    name="Trazabilidad SHA-256 y Ausencia de Valores Centinela",
                    status=_rule_status(trace_pct),
                    pass_rate_pct=format_decimal(trace_pct),
                    description=(
                        "Comprueba lineage_hash SHA-256 de 64 caracteres, fechas válidas >= 2000-01-01 "
                        "y presupuesto_oficial positivo sin centinelas de error."
                    ),
                ),
            ]

            if global_score is None:
                global_score = self._clamp_pct(
                    (lz_pct + dv_pct + dec_pct + comp_pct + trace_pct) / Decimal("5")
                )

            return DataQualityResponse(
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
                global_quality_score=format_decimal(global_score),
                total_records=total_contracts,
                total_quarantined=quarantine_total,
                by_source=by_source,
                by_buyer=by_buyer,
                business_rules=business_rules,
            )

