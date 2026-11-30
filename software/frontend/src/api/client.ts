import type {
  BuyerProfileResponse,
  CompetencyQuestionListResponse,
  CompetencyQuestionRunResponse,
  ContractDetail,
  ContractListResponse,
  DataQualityResponse,
  EntityGraphResponse,
  EntityListResponse,
  EntityType,
  ExecutiveSummary,
  GoodProcurementResponse,
  GoodProcurementWeights,
  HealthResponse,
  HybridSearchRequest,
  HybridSearchResponse,
  MarketsAnalysisResponse,
  OcdsReleasePackage,
  RagQueryRequest,
  RagQueryResponse,
  RedFlagListResponse,
  RiskTier,
  SpendingDimension,
  SpendingExplorerResponse,
  SupplierProfileResponse,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(`API ${status}: ${detail}`);
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const usp = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== null && String(val).trim() !== "") {
      usp.set(key, String(val));
    }
  }
  const str = usp.toString();
  return str ? `?${str}` : "";
}

export interface ContractsFilterParams {
  departamento?: string;
  codigo_divipola?: string;
  codigo_unspsc?: string;
  modalidad?: string;
  risk_tier?: RiskTier | "";
  min_valor?: string;
  max_valor?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface EntitiesFilterParams {
  entity_type?: EntityType | "";
  risk_tier?: RiskTier | "";
  q?: string;
  limit?: number;
  offset?: number;
}

export interface RedFlagsFilterParams {
  rule_id?: string;
  severity?: RiskTier | "";
  departamento?: string;
  limit?: number;
  offset?: number;
}

export const apiClient = {
  getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>("/health");
  },

  getSummary(): Promise<ExecutiveSummary> {
    return requestJson<ExecutiveSummary>("/api/v1/summary");
  },

  listContracts(params: ContractsFilterParams = {}): Promise<ContractListResponse> {
    const qs = buildQuery({
      departamento: params.departamento,
      codigo_divipola: params.codigo_divipola,
      codigo_unspsc: params.codigo_unspsc,
      modalidad: params.modalidad,
      risk_tier: params.risk_tier || undefined,
      min_valor: params.min_valor,
      max_valor: params.max_valor,
      q: params.q,
      limit: params.limit ?? 25,
      offset: params.offset ?? 0,
    });
    return requestJson<ContractListResponse>(`/api/v1/contracts${qs}`);
  },

  getContractDetail(idContrato: string): Promise<ContractDetail> {
    return requestJson<ContractDetail>(
      `/api/v1/contracts/${encodeURIComponent(idContrato)}`
    );
  },

  listEntities(params: EntitiesFilterParams = {}): Promise<EntityListResponse> {
    const qs = buildQuery({
      entity_type: params.entity_type || undefined,
      risk_tier: params.risk_tier || undefined,
      q: params.q,
      limit: params.limit ?? 30,
      offset: params.offset ?? 0,
    });
    return requestJson<EntityListResponse>(`/api/v1/entities${qs}`);
  },

  getEntityGraph(entityId: string): Promise<EntityGraphResponse> {
    return requestJson<EntityGraphResponse>(
      `/api/v1/entities/${encodeURIComponent(entityId)}/graph`
    );
  },

  listRedFlags(params: RedFlagsFilterParams = {}): Promise<RedFlagListResponse> {
    const qs = buildQuery({
      rule_id: params.rule_id,
      severity: params.severity || undefined,
      departamento: params.departamento,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    });
    return requestJson<RedFlagListResponse>(`/api/v1/red-flags${qs}`);
  },

  hybridSearch(payload: HybridSearchRequest): Promise<HybridSearchResponse> {
    return requestJson<HybridSearchResponse>("/api/v1/search/hybrid", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  ragQuery(payload: RagQueryRequest): Promise<RagQueryResponse> {
    return requestJson<RagQueryResponse>("/api/v1/rag/query", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getSpendingExplorer(params: {
    dimension?: SpendingDimension;
    departamento?: string;
    sector?: string;
  } = {}): Promise<SpendingExplorerResponse> {
    const qs = buildQuery({
      dimension: params.dimension ?? "sector",
      departamento: params.departamento,
      sector: params.sector,
    });
    return requestJson<SpendingExplorerResponse>(`/api/v1/spending/explorer${qs}`);
  },

  getMarketsAnalysis(): Promise<MarketsAnalysisResponse> {
    return requestJson<MarketsAnalysisResponse>("/api/v1/markets");
  },

  getGoodProcurementScores(
    weights: Partial<GoodProcurementWeights> = {}
  ): Promise<GoodProcurementResponse> {
    const qs = buildQuery({
      w_transparency: weights.w_transparency,
      w_integrity: weights.w_integrity,
      w_rf001: weights.w_rf001,
      w_rf002: weights.w_rf002,
      w_rf003: weights.w_rf003,
      w_rf004: weights.w_rf004,
      w_rf005: weights.w_rf005,
    });
    return requestJson<GoodProcurementResponse>(`/api/v1/scores/good-procurement${qs}`);
  },

  getBuyerProfile(nitEntidad: string): Promise<BuyerProfileResponse> {
    return requestJson<BuyerProfileResponse>(
      `/api/v1/buyers/${encodeURIComponent(nitEntidad)}`
    );
  },

  getSupplierProfile(entityId: string): Promise<SupplierProfileResponse> {
    return requestJson<SupplierProfileResponse>(
      `/api/v1/suppliers/${encodeURIComponent(entityId)}`
    );
  },

  getContractOcds(idContrato: string): Promise<OcdsReleasePackage> {
    return requestJson<OcdsReleasePackage>(
      `/api/v1/contracts/${encodeURIComponent(idContrato)}/ocds`
    );
  },

  getOcdsPackageUrl(params: {
    departamento?: string;
    modalidad?: string;
    limit?: number;
  } = {}): string {
    const qs = buildQuery({
      departamento: params.departamento,
      modalidad: params.modalidad,
      limit: params.limit ?? 50,
    });
    return `${API_BASE}/api/v1/ocds/package${qs}`;
  },

  getContractOcdsUrl(idContrato: string): string {
    return `${API_BASE}/api/v1/contracts/${encodeURIComponent(idContrato)}/ocds`;
  },

  getExportContractsUrl(params: {
    format: "csv" | "json";
    departamento?: string;
    modalidad?: string;
    risk_tier?: RiskTier | "";
  }): string {
    const qs = buildQuery({
      format: params.format,
      departamento: params.departamento,
      modalidad: params.modalidad,
      risk_tier: params.risk_tier || undefined,
    });
    return `${API_BASE}/api/v1/export/contracts${qs}`;
  },

  listCompetencyQuestions(): Promise<CompetencyQuestionListResponse> {
    return requestJson<CompetencyQuestionListResponse>("/api/v1/competency-questions");
  },

  runCompetencyQuestion(questionId: string): Promise<CompetencyQuestionRunResponse> {
    return requestJson<CompetencyQuestionRunResponse>(
      `/api/v1/competency-questions/${encodeURIComponent(questionId)}/run`,
      { method: "POST" }
    );
  },

  getDataQuality(): Promise<DataQualityResponse> {
    return requestJson<DataQualityResponse>("/api/v1/data-quality");
  },
};

