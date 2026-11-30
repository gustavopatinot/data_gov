import type {
  ContractDetail,
  ContractListResponse,
  EntityGraphResponse,
  EntityListResponse,
  EntityType,
  ExecutiveSummary,
  HealthResponse,
  HybridSearchRequest,
  HybridSearchResponse,
  RagQueryRequest,
  RagQueryResponse,
  RedFlagListResponse,
  RiskTier,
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
};
