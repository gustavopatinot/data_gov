"""Pydantic v2 API schemas matching contracts/api_v1.openapi.yaml.

All monetary values are represented as exact decimal strings matching ``^-?\\d+\\.\\d{2}$``
(DECIMAL(18,2)) via ``decimal.Decimal`` quantization — never floating-point types.
All domain identifiers (NIT, DIVIPOLA, UNSPSC, id_contrato) remain strings.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DECIMAL_QUANT = Decimal("0.01")
DECIMAL_PATTERN = r"^-?\d+\.\d{2}$"
DECIMAL_QUERY_PATTERN = r"^-?\d+(\.\d{1,2})?$"

DecimalString = Annotated[str, StringConstraints(pattern=DECIMAL_PATTERN)]
RiskTier = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
EntityType = Literal["SUPPLIER", "CONSORTIUM_UT", "BUYER"]


def format_decimal(value: Decimal | int | str | None) -> str:
    """Format an exact numeric value into a 2-decimal DECIMAL(18,2) string."""
    if value is None:
        return "0.00"
    if isinstance(value, Decimal):
        dec = value
    else:
        try:
            dec = Decimal(str(value).strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Invalid exact decimal value: {value!r}") from exc
    quantized = dec.quantize(DECIMAL_QUANT, rounding=ROUND_HALF_UP)
    if quantized == Decimal("-0.00"):
        quantized = Decimal("0.00")
    return f"{quantized:.2f}"


def format_iso_date(value: date | datetime | str | None) -> str:
    """Format a date-like value as ISO-8601 string (YYYY-MM-DD)."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


class BaseSchema(BaseModel):
    """Base Pydantic schema with strict extra-field handling."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class HealthResponse(BaseSchema):
    status: Literal["ok", "degraded"]
    db_connected: bool
    dataset_version: str
    cutoff_date: str
    gold_contracts_count: int
    red_flags_count: int


class SeverityCount(BaseSchema):
    severity: str
    count: int


class DepartmentSummary(BaseSchema):
    departamento: str
    codigo_divipola_prefix: str
    contracts: int
    total_value_cop: DecimalString
    flags: int


class ModalitySummary(BaseSchema):
    modalidad: str
    contracts: int
    total_value_cop: DecimalString


class ExecutiveSummary(BaseSchema):
    dataset_version: str
    cutoff_date: str
    total_contracts: int
    total_value_cop: DecimalString
    total_additions_cop: DecimalString
    total_entities_resolved: int
    total_red_flags: int
    contracts_with_flags: int
    value_at_risk_cop: DecimalString
    by_severity: list[SeverityCount]
    by_department: list[DepartmentSummary]
    by_modality: list[ModalitySummary]


class ContractSummary(BaseSchema):
    id_contrato: str
    ocid: str
    source_dataset: str
    nombre_entidad: str
    nit_entidad_norm: str
    codigo_divipola: str
    departamento: str
    municipio: str
    nombre_contratista: str
    nit_contratista_norm: str
    es_consorcio_ut: bool
    codigo_unspsc: str
    descripcion_unspsc: str = ""
    modalidad_contratacion: str
    tipo_contrato: str = ""
    estado_contrato: str
    objeto_contrato: str
    fecha_firma: str
    valor_contrato: DecimalString
    valor_adiciones: DecimalString
    valor_total: DecimalString
    flags_count: int
    max_severity: str
    dataset_version: str
    cutoff_date: str
    lineage_hash: str


class ContractListResponse(BaseSchema):
    total: int
    limit: int
    offset: int
    items: list[ContractSummary]


class UtMembershipItem(BaseSchema):
    member_entity_id: str
    member_nit_canonical: str
    member_name: str
    porcentaje_participacion: DecimalString
    valor_participacion_cop: DecimalString


class RedFlagItem(BaseSchema):
    flag_id: str
    id_contrato: str
    entity_id_contratista: str = ""
    nombre_entidad: str = ""
    nombre_contratista: str = ""
    departamento: str = ""
    valor_total: DecimalString = "0.00"
    rule_id: str
    rule_name: str
    legal_basis: str
    severity: str
    risk_points: int
    metric_value: DecimalString
    threshold_value: DecimalString
    explanation: str
    rule_sql_hash: str
    dataset_version: str
    cutoff_date: str
    lineage_hash: str


class ContractDetail(ContractSummary):
    id_proceso: str
    fecha_publicacion: str
    fecha_inicio: str
    fecha_fin: str
    dias_publicacion: int
    numero_oferentes: int
    valor_pagado: DecimalString
    presupuesto_oficial: DecimalString
    ratio_adiciones_pct: DecimalString
    tiene_sancion_paco: bool
    red_flags: list[RedFlagItem]
    ut_members: list[UtMembershipItem]


class ResolvedEntityItem(BaseSchema):
    entity_id: str
    nit_canonical: str
    dv_valido: bool
    canonical_name: str
    entity_type: str
    aliases: list[str]
    raw_nits: list[str]
    total_contratos: int
    valor_total_cop: DecimalString
    tiene_sancion_paco: bool
    risk_score: int
    risk_tier: str
    total_flags: int


class EntityListResponse(BaseSchema):
    total: int
    limit: int
    offset: int
    items: list[ResolvedEntityItem]


class GraphNode(BaseSchema):
    id: str
    label: str
    node_type: str
    risk_tier: str
    sanctioned: bool


class GraphEdge(BaseSchema):
    edge_id: str
    source: str
    target: str
    relation_type: str
    weight_count: int
    total_valor_cop: DecimalString
    sample_contract_id: str


class EntityGraphResponse(BaseSchema):
    center_entity_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class RedFlagListResponse(BaseSchema):
    total: int
    limit: int
    offset: int
    items: list[RedFlagItem]


class HybridSearchRequest(BaseSchema):
    query: str = Field(..., min_length=2)
    departamento: str | None = None
    codigo_divipola: str | None = None
    codigo_unspsc: str | None = None
    modalidad: str | None = None
    min_valor: str | None = Field(default=None, pattern=DECIMAL_QUERY_PATTERN)
    max_valor: str | None = Field(default=None, pattern=DECIMAL_QUERY_PATTERN)
    only_flagged: bool = False
    top_k: int = Field(default=10, ge=1, le=50)


class HybridSearchHit(BaseSchema):
    id_contrato: str
    score: float
    semantic_score: float
    structured_boost: float
    nombre_entidad: str
    nombre_contratista: str
    departamento: str
    modalidad_contratacion: str = ""
    objeto_contrato: str
    valor_total: DecimalString
    flags_count: int
    dataset_version: str
    cutoff_date: str
    lineage_hash: str


class HybridSearchResponse(BaseSchema):
    query: str
    total_candidates: int
    latency_ms: float
    hits: list[HybridSearchHit]


class RagQueryRequest(BaseSchema):
    question: str = Field(..., min_length=3)
    departamento: str | None = None
    codigo_unspsc: str | None = None
    only_flagged: bool = False
    top_k: int = Field(default=5, ge=1, le=15)


class RagCitation(BaseSchema):
    id_contrato: str
    nombre_entidad: str
    nombre_contratista: str
    valor_total: DecimalString
    valor_adiciones: DecimalString
    dataset_version: str
    cutoff_date: str
    lineage_hash: str
    red_flag_rules: list[str]


class RagQueryResponse(BaseSchema):
    question: str
    grounded: bool
    refusal_reason: str | None = None
    answer: str
    citations: list[RagCitation]
    latency_ms: float
    dataset_version: str
    cutoff_date: str
