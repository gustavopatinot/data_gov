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


# ---------------------------------------------------------------------------
# Modo Colombia v2 Schemas (USAspending / TED / OCDS 1.1 / Opentender / PPDS)
# ---------------------------------------------------------------------------

SpendingDimension = Literal["region", "departamento", "entidad", "sector", "modalidad"]


class SpendingNode(BaseSchema):
    key: str
    label: str
    sublabel: str = ""
    contracts: int
    total_value_cop: DecimalString
    share_pct: DecimalString
    flags_count: int


class DepartmentMapMetric(BaseSchema):
    codigo_departamento: str
    departamento: str
    region: str
    contracts: int
    total_value_cop: DecimalString
    flags_count: int
    good_procurement_score: DecimalString


class SpendingExplorerResponse(BaseSchema):
    dimension: str
    total_value_cop: DecimalString
    total_contracts: int
    nodes: list[SpendingNode]
    map_departments: list[DepartmentMapMetric]
    dataset_version: str
    cutoff_date: str


class MarketSectorItem(BaseSchema):
    codigo_unspsc: str
    descripcion_unspsc: str
    sector: str
    total_contratos: int
    unique_buyers: int
    unique_suppliers: int
    valor_total_cop: DecimalString
    hhi_index: DecimalString
    hhi_tier: str
    top4_share_pct: DecimalString
    single_bidder_pct: DecimalString
    direct_contracting_pct: DecimalString
    consortium_share_pct: DecimalString
    avg_good_procurement_score: DecimalString
    top_supplier_entity_id: str
    top_supplier_name: str


class MarketsAnalysisResponse(BaseSchema):
    dataset_version: str
    cutoff_date: str
    avg_hhi: DecimalString
    avg_single_bidder_pct: DecimalString
    avg_direct_contracting_pct: DecimalString
    sectors: list[MarketSectorItem]


class GoodProcurementItem(BaseSchema):
    nit_entidad_norm: str
    nombre_entidad: str
    codigo_divipola: str
    departamento: str
    municipio: str
    total_contratos: int
    valor_total_cop: DecimalString
    transparency_score: DecimalString
    integrity_score: DecimalString
    good_procurement_score: DecimalString
    pct_complete_fields: DecimalString
    pct_valid_dian_dv: DecimalString
    pct_open_competition: DecimalString
    pct_multi_bidder: DecimalString
    rf001_rate_pct: DecimalString
    rf002_rate_pct: DecimalString
    rf003_rate_pct: DecimalString
    rf004_rate_pct: DecimalString
    rf005_rate_pct: DecimalString


class GoodProcurementResponse(BaseSchema):
    dataset_version: str
    cutoff_date: str
    weights: dict[str, float]
    avg_transparency_score: DecimalString
    avg_integrity_score: DecimalString
    avg_good_procurement_score: DecimalString
    buyers: list[GoodProcurementItem]


class BuyerTopSupplier(BaseSchema):
    entity_id: str
    canonical_name: str
    contracts: int
    total_value_cop: DecimalString


class MonthlySpendPoint(BaseSchema):
    month: str
    contracts: int
    total_value_cop: DecimalString


class BuyerProfileResponse(BaseSchema):
    nit_entidad_norm: str
    nombre_entidad: str
    codigo_divipola: str
    departamento: str
    municipio: str
    total_contratos: int
    valor_total_cop: DecimalString
    valor_adiciones_cop: DecimalString
    pct_contratacion_directa: DecimalString
    transparency_score: DecimalString
    integrity_score: DecimalString
    good_procurement_score: DecimalString
    top_suppliers: list[BuyerTopSupplier]
    by_modality: list[ModalitySummary]
    monthly_spend: list[MonthlySpendPoint]
    recent_contracts: list[ContractSummary]
    red_flags: list[RedFlagItem]


class SupplierTopBuyer(BaseSchema):
    nit_entidad_norm: str
    nombre_entidad: str
    departamento: str
    contracts: int
    total_value_cop: DecimalString


class SupplierConsortiumMembership(BaseSchema):
    id_contrato: str
    consortium_entity_id: str
    consortium_name: str
    member_entity_id: str
    member_name: str
    porcentaje_participacion: DecimalString
    valor_participacion_cop: DecimalString


class SupplierProfileResponse(BaseSchema):
    entity_id: str
    nit_canonical: str
    dv_valido: bool
    canonical_name: str
    entity_type: str
    aliases: list[str]
    raw_nits: list[str]
    tiene_sancion_paco: bool
    total_contratos: int
    valor_total_cop: DecimalString
    risk_score: int
    risk_tier: str
    total_flags: int
    top_buyers: list[SupplierTopBuyer]
    consortia_memberships: list[SupplierConsortiumMembership]
    contracts: list[ContractSummary]
    red_flags: list[RedFlagItem]


class OcdsPublisher(BaseSchema):
    name: str
    scheme: str


class OcdsReleasePackage(BaseSchema):
    version: str = "1.1"
    uri: str
    publishedDate: str
    publisher: OcdsPublisher
    license: str
    releases: list[dict[str, object]]


class CompetencyQuestionMeta(BaseSchema):
    question_id: str
    title: str
    category: str
    inspired_by: str
    description: str
    sql_hash: str


class CompetencyQuestionListResponse(BaseSchema):
    items: list[CompetencyQuestionMeta]


class CompetencyQuestionRunResponse(BaseSchema):
    question_id: str
    title: str
    sql_query: str
    sql_hash: str
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int
    elapsed_ms: float
    dataset_version: str
    cutoff_date: str


class DataQualityMetricItem(BaseSchema):
    metric_id: str
    scope_type: str
    scope_key: str
    scope_label: str
    total_records: int
    completeness_pct: DecimalString
    valid_dian_dv_pct: DecimalString
    leading_zeros_preserved_pct: DecimalString
    exact_decimal_pct: DecimalString
    sentinel_or_null_count: int
    quarantine_count: int
    overall_quality_score: DecimalString


class DataQualityRuleItem(BaseSchema):
    rule_id: str
    name: str
    status: str
    pass_rate_pct: DecimalString
    description: str


class DataQualityResponse(BaseSchema):
    dataset_version: str
    cutoff_date: str
    global_quality_score: DecimalString
    total_records: int
    total_quarantined: int
    by_source: list[DataQualityMetricItem]
    by_buyer: list[DataQualityMetricItem]
    business_rules: list[DataQualityRuleItem]

