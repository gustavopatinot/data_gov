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
