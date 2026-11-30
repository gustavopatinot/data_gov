/**
 * TypeScript contract types matching contracts/api_v1.openapi.yaml 100%.
 * All monetary amounts are exact DECIMAL(18,2) strings ("450000000.00") — never numbers.
 * All domain identifiers (NIT, DIVIPOLA, UNSPSC, id_contrato) are strings.
 */

export type DecimalString = string;
export type RiskTier = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type EntityType = "SUPPLIER" | "CONSORTIUM_UT" | "BUYER";

export interface HealthResponse {
  status: "ok" | "degraded";
  db_connected: boolean;
  dataset_version: string;
  cutoff_date: string;
  gold_contracts_count: number;
  red_flags_count: number;
}

export interface SeverityCount {
  severity: string;
  count: number;
}

export interface DepartmentSummary {
  departamento: string;
  codigo_divipola_prefix: string;
  contracts: number;
  total_value_cop: DecimalString;
  flags: number;
}

export interface ModalitySummary {
  modalidad: string;
  contracts: number;
  total_value_cop: DecimalString;
}

export interface ExecutiveSummary {
  dataset_version: string;
  cutoff_date: string;
  total_contracts: number;
  total_value_cop: DecimalString;
  total_additions_cop: DecimalString;
  total_entities_resolved: number;
  total_red_flags: number;
  contracts_with_flags: number;
  value_at_risk_cop: DecimalString;
  by_severity: SeverityCount[];
  by_department: DepartmentSummary[];
  by_modality: ModalitySummary[];
}

export interface ContractSummary {
  id_contrato: string;
  ocid: string;
  source_dataset: string;
  nombre_entidad: string;
  nit_entidad_norm: string;
  codigo_divipola: string;
  departamento: string;
  municipio: string;
  nombre_contratista: string;
  nit_contratista_norm: string;
  es_consorcio_ut: boolean;
  codigo_unspsc: string;
  descripcion_unspsc?: string;
  modalidad_contratacion: string;
  tipo_contrato?: string;
  estado_contrato: string;
  objeto_contrato: string;
  fecha_firma: string;
  valor_contrato: DecimalString;
  valor_adiciones: DecimalString;
  valor_total: DecimalString;
  flags_count: number;
  max_severity: string;
  dataset_version: string;
  cutoff_date: string;
  lineage_hash: string;
}

export interface ContractListResponse {
  total: number;
  limit: number;
  offset: number;
  items: ContractSummary[];
}

export interface UtMembershipItem {
  member_entity_id: string;
  member_nit_canonical: string;
  member_name: string;
  porcentaje_participacion: DecimalString;
  valor_participacion_cop: DecimalString;
}

export interface RedFlagItem {
  flag_id: string;
  id_contrato: string;
  entity_id_contratista?: string;
  nombre_entidad?: string;
  nombre_contratista?: string;
  departamento?: string;
  valor_total?: DecimalString;
  rule_id: string;
  rule_name: string;
  legal_basis: string;
  severity: string;
  risk_points: number;
  metric_value: DecimalString;
  threshold_value: DecimalString;
  explanation: string;
  rule_sql_hash: string;
  dataset_version: string;
  cutoff_date: string;
  lineage_hash: string;
}

export interface ContractDetail extends ContractSummary {
  id_proceso: string;
  fecha_publicacion: string;
  fecha_inicio: string;
  fecha_fin: string;
  dias_publicacion: number;
  numero_oferentes: number;
  valor_pagado: DecimalString;
  presupuesto_oficial: DecimalString;
  ratio_adiciones_pct: DecimalString;
  tiene_sancion_paco: boolean;
  red_flags: RedFlagItem[];
  ut_members: UtMembershipItem[];
}

export interface ResolvedEntityItem {
  entity_id: string;
  nit_canonical: string;
  dv_valido: boolean;
  canonical_name: string;
  entity_type: string;
  aliases: string[];
  raw_nits: string[];
  total_contratos: number;
  valor_total_cop: DecimalString;
  tiene_sancion_paco: boolean;
  risk_score: number;
  risk_tier: string;
  total_flags: number;
}

export interface EntityListResponse {
  total: number;
  limit: number;
  offset: number;
  items: ResolvedEntityItem[];
}

export interface GraphNode {
  id: string;
  label: string;
  node_type: string;
  risk_tier: string;
  sanctioned: boolean;
}

export interface GraphEdge {
  edge_id: string;
  source: string;
  target: string;
  relation_type: string;
  weight_count: number;
  total_valor_cop: DecimalString;
  sample_contract_id: string;
}

export interface EntityGraphResponse {
  center_entity_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface RedFlagListResponse {
  total: number;
  limit: number;
  offset: number;
  items: RedFlagItem[];
}

export interface HybridSearchRequest {
  query: string;
  departamento?: string;
  codigo_divipola?: string;
  codigo_unspsc?: string;
  modalidad?: string;
  min_valor?: string;
  max_valor?: string;
  only_flagged?: boolean;
  top_k?: number;
}

export interface HybridSearchHit {
  id_contrato: string;
  score: number;
  semantic_score: number;
  structured_boost: number;
  nombre_entidad: string;
  nombre_contratista: string;
  departamento: string;
  modalidad_contratacion?: string;
  objeto_contrato: string;
  valor_total: DecimalString;
  flags_count: number;
  dataset_version: string;
  cutoff_date: string;
  lineage_hash: string;
}

export interface HybridSearchResponse {
  query: string;
  total_candidates: number;
  latency_ms: number;
  hits: HybridSearchHit[];
}

export interface RagQueryRequest {
  question: string;
  departamento?: string;
  codigo_unspsc?: string;
  only_flagged?: boolean;
  top_k?: number;
}

export interface RagCitation {
  id_contrato: string;
  nombre_entidad: string;
  nombre_contratista: string;
  valor_total: DecimalString;
  valor_adiciones: DecimalString;
  dataset_version: string;
  cutoff_date: string;
  lineage_hash: string;
  red_flag_rules: string[];
}

export interface RagQueryResponse {
  question: string;
  grounded: boolean;
  refusal_reason: string | null;
  answer: string;
  citations: RagCitation[];
  latency_ms: number;
  dataset_version: string;
  cutoff_date: string;
}

/* Modo Colombia v2 Types */

export type SpendingDimension =
  | "region"
  | "departamento"
  | "entidad"
  | "sector"
  | "modalidad";

export interface SpendingNode {
  key: string;
  label: string;
  sublabel?: string;
  contracts: number;
  total_value_cop: DecimalString;
  share_pct: DecimalString;
  flags_count: number;
}

export interface DepartmentMapMetric {
  codigo_departamento: string;
  departamento: string;
  region: string;
  contracts: number;
  total_value_cop: DecimalString;
  flags_count: number;
  good_procurement_score: DecimalString;
}

export interface SpendingExplorerResponse {
  dimension: SpendingDimension | string;
  total_value_cop: DecimalString;
  total_contracts: number;
  nodes: SpendingNode[];
  map_departments: DepartmentMapMetric[];
  dataset_version: string;
  cutoff_date: string;
}

export interface MarketSectorItem {
  codigo_unspsc: string;
  descripcion_unspsc: string;
  sector: string;
  total_contratos: number;
  unique_buyers: number;
  unique_suppliers: number;
  valor_total_cop: DecimalString;
  hhi_index: DecimalString;
  hhi_tier: string;
  top4_share_pct: DecimalString;
  single_bidder_pct: DecimalString;
  direct_contracting_pct: DecimalString;
  consortium_share_pct: DecimalString;
  avg_good_procurement_score: DecimalString;
  top_supplier_entity_id: string;
  top_supplier_name: string;
}

export interface MarketsAnalysisResponse {
  dataset_version: string;
  cutoff_date: string;
  avg_hhi: DecimalString;
  avg_single_bidder_pct: DecimalString;
  avg_direct_contracting_pct: DecimalString;
  sectors: MarketSectorItem[];
}

export interface GoodProcurementItem {
  nit_entidad_norm: string;
  nombre_entidad: string;
  codigo_divipola: string;
  departamento: string;
  municipio: string;
  total_contratos: number;
  valor_total_cop: DecimalString;
  transparency_score: DecimalString;
  integrity_score: DecimalString;
  good_procurement_score: DecimalString;
  pct_complete_fields: DecimalString;
  pct_valid_dian_dv: DecimalString;
  pct_open_competition: DecimalString;
  pct_multi_bidder: DecimalString;
  rf001_rate_pct: DecimalString;
  rf002_rate_pct: DecimalString;
  rf003_rate_pct: DecimalString;
  rf004_rate_pct: DecimalString;
  rf005_rate_pct: DecimalString;
}

export interface GoodProcurementWeights {
  w_transparency: number;
  w_integrity: number;
  w_rf001: number;
  w_rf002: number;
  w_rf003: number;
  w_rf004: number;
  w_rf005: number;
}

export interface GoodProcurementResponse {
  dataset_version: string;
  cutoff_date: string;
  weights: Record<string, number>;
  avg_transparency_score: DecimalString;
  avg_integrity_score: DecimalString;
  avg_good_procurement_score: DecimalString;
  buyers: GoodProcurementItem[];
}

export interface BuyerTopSupplier {
  entity_id: string;
  canonical_name: string;
  contracts: number;
  total_value_cop: DecimalString;
}

export interface MonthlySpendPoint {
  month: string;
  contracts: number;
  total_value_cop: DecimalString;
}

export interface BuyerProfileResponse {
  nit_entidad_norm: string;
  nombre_entidad: string;
  codigo_divipola: string;
  departamento: string;
  municipio: string;
  total_contratos: number;
  valor_total_cop: DecimalString;
  valor_adiciones_cop: DecimalString;
  pct_contratacion_directa: DecimalString;
  transparency_score: DecimalString;
  integrity_score: DecimalString;
  good_procurement_score: DecimalString;
  top_suppliers: BuyerTopSupplier[];
  by_modality: ModalitySummary[];
  monthly_spend: MonthlySpendPoint[];
  recent_contracts: ContractSummary[];
  red_flags: RedFlagItem[];
}

export interface SupplierTopBuyer {
  nit_entidad_norm: string;
  nombre_entidad: string;
  departamento: string;
  contracts: number;
  total_value_cop: DecimalString;
}

export interface SupplierConsortiumMembership {
  id_contrato: string;
  consortium_entity_id: string;
  consortium_name: string;
  member_entity_id: string;
  member_name: string;
  porcentaje_participacion: DecimalString;
  valor_participacion_cop: DecimalString;
}

export interface SupplierProfileResponse {
  entity_id: string;
  nit_canonical: string;
  dv_valido: boolean;
  canonical_name: string;
  entity_type: string;
  aliases: string[];
  raw_nits: string[];
  tiene_sancion_paco: boolean;
  total_contratos: number;
  valor_total_cop: DecimalString;
  risk_score: number;
  risk_tier: string;
  total_flags: number;
  top_buyers: SupplierTopBuyer[];
  consortia_memberships: SupplierConsortiumMembership[];
  contracts: ContractSummary[];
  red_flags: RedFlagItem[];
}

export interface OcdsReleasePackage {
  version: string;
  uri: string;
  publishedDate: string;
  publisher: {
    name: string;
    scheme: string;
  };
  license: string;
  releases: Record<string, unknown>[];
}

export interface CompetencyQuestionMeta {
  question_id: string;
  title: string;
  category: string;
  inspired_by: string;
  description: string;
  sql_hash: string;
}

export interface CompetencyQuestionListResponse {
  items: CompetencyQuestionMeta[];
}

export interface CompetencyQuestionRunResponse {
  question_id: string;
  title: string;
  sql_query: string;
  sql_hash: string;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  elapsed_ms: number;
  dataset_version: string;
  cutoff_date: string;
}

export interface DataQualityMetricItem {
  metric_id: string;
  scope_type: string;
  scope_key: string;
  scope_label: string;
  total_records: number;
  completeness_pct: DecimalString;
  valid_dian_dv_pct: DecimalString;
  leading_zeros_preserved_pct: DecimalString;
  exact_decimal_pct: DecimalString;
  sentinel_or_null_count: number;
  quarantine_count: number;
  overall_quality_score: DecimalString;
}

export interface DataQualityRuleItem {
  rule_id: string;
  name: string;
  status: string;
  pass_rate_pct: DecimalString;
  description: string;
}

export interface DataQualityResponse {
  dataset_version: string;
  cutoff_date: string;
  global_quality_score: DecimalString;
  total_records: number;
  total_quarantined: number;
  by_source: DataQualityMetricItem[];
  by_buyer: DataQualityMetricItem[];
  business_rules: DataQualityRuleItem[];
}

export type ProfileTarget =
  | { type: "buyer"; id: string }
  | { type: "supplier"; id: string };

