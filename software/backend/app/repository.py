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
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from software.backend.app.schemas import (
    ContractDetail,
    ContractListResponse,
    ContractSummary,
    DepartmentSummary,
    EntityGraphResponse,
    EntityListResponse,
    ExecutiveSummary,
    GraphEdge,
    GraphNode,
    HealthResponse,
    ModalitySummary,
    RedFlagItem,
    RedFlagListResponse,
    ResolvedEntityItem,
    SeverityCount,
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
                'gold_entity_risk_scores'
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
