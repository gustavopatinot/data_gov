import { useState } from "react";
import { apiClient } from "../api/client";
import type { HybridSearchResponse, RagQueryResponse } from "../types/api";
import { formatExactCop, shortHash } from "../utils/format";

interface SearchRagViewProps {
  departments: string[];
  onOpenContract: (idContrato: string) => void;
}

const PRESET_AUDIT_PROMPTS: {
  label: string;
  question: string;
  departamento?: string;
  onlyFlagged?: boolean;
  isRefusalDemo?: boolean;
}[] = [
  {
    label: "Sobrecosto adiciones > 50% en Medellín",
    question:
      "¿Qué contratos de malla vial en Medellín presentan sobrecosto por adiciones superiores al 50%?",
    departamento: "Antioquia",
    onlyFlagged: true,
  },
  {
    label: "Fraccionamiento PAE en Bello",
    question:
      "¿Cuáles contratos de alimentación escolar PAE en Bello tienen alertas de fraccionamiento?",
    departamento: "Antioquia",
    onlyFlagged: true,
  },
  {
    label: "Contratistas con sanción PACO vigente",
    question:
      "¿Qué contratos tiene Infraestructura Express del Caribe con sanción PACO vigente?",
    onlyFlagged: true,
  },
  {
    label: "Telemedicina UT Salud Digital Caribe",
    question:
      "¿Qué contrato ejecutó UT Salud Digital Caribe para telemedicina en Bogotá?",
    departamento: "Bogotá D.C.",
  },
  {
    label: "Prueba de Rechazo Seguro (sin evidencia)",
    question:
      "¿Qué contratos de cohetes espaciales orbitales firmó la Gobernación de Marte en 1995?",
    isRefusalDemo: true,
  },
];

export function SearchRagView({ departments, onOpenContract }: SearchRagViewProps) {
  const [mode, setMode] = useState<"rag" | "hybrid">("rag");

  // RAG state
  const [question, setQuestion] = useState("");
  const [ragDept, setRagDept] = useState("");
  const [ragUnspsc, setRagUnspsc] = useState("");
  const [ragOnlyFlagged, setRagOnlyFlagged] = useState(false);
  const [ragLoading, setRagLoading] = useState(false);
  const [ragError, setRagError] = useState<string | null>(null);
  const [ragResponse, setRagResponse] = useState<RagQueryResponse | null>(null);

  // Hybrid search state
  const [searchQuery, setSearchQuery] = useState("");
  const [hybridDept, setHybridDept] = useState("");
  const [hybridDivipola, setHybridDivipola] = useState("");
  const [hybridMinValor, setHybridMinValor] = useState("");
  const [hybridOnlyFlagged, setHybridOnlyFlagged] = useState(false);
  const [hybridLoading, setHybridLoading] = useState(false);
  const [hybridError, setHybridError] = useState<string | null>(null);
  const [hybridResponse, setHybridResponse] = useState<HybridSearchResponse | null>(null);

  const executeRag = async (
    qText: string,
    dept = ragDept,
    unspsc = ragUnspsc,
    flagged = ragOnlyFlagged
  ) => {
    const trimmed = qText.trim();
    if (trimmed.length < 3) return;
    setRagLoading(true);
    setRagError(null);
    try {
      const res = await apiClient.ragQuery({
        question: trimmed,
        departamento: dept || undefined,
        codigo_unspsc: unspsc || undefined,
        only_flagged: flagged,
        top_k: 5,
      });
      setRagResponse(res);
    } catch (err: unknown) {
      setRagError(err instanceof Error ? err.message : "Error ejecutando consulta RAG");
    } finally {
      setRagLoading(false);
    }
  };

  const executeHybridSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchQuery.trim();
    if (trimmed.length < 2) return;
    setHybridLoading(true);
    setHybridError(null);
    try {
      const res = await apiClient.hybridSearch({
        query: trimmed,
        departamento: hybridDept || undefined,
        codigo_divipola: hybridDivipola.trim() || undefined,
        min_valor: hybridMinValor.trim() || undefined,
        only_flagged: hybridOnlyFlagged,
        top_k: 12,
      });
      setHybridResponse(res);
    } catch (err: unknown) {
      setHybridError(err instanceof Error ? err.message : "Error ejecutando búsqueda híbrida");
    } finally {
      setHybridLoading(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Buscador Híbrido y Asistente RAG Forense</h1>
          <p className="page-subtitle">
            Recuperación semántica + filtros estructurados DuckDB con verificación estricta de citas (<code className="mono">id_contrato</code> + <code className="mono">DECIMAL(18,2)</code>) y rechazo seguro ante ausencia de evidencia.
          </p>
        </div>
        <div className="segmented" role="tablist" aria-label="Modo de investigación">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "rag"}
            className={mode === "rag" ? "active" : ""}
            onClick={() => setMode("rag")}
          >
            Asistente RAG Forense
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "hybrid"}
            className={mode === "hybrid" ? "active" : ""}
            onClick={() => setMode("hybrid")}
          >
            Búsqueda Híbrida Estructurada
          </button>
        </div>
      </div>

      {mode === "rag" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <section className="panel">
            <div className="panel-body">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void executeRag(question);
                }}
                style={{ display: "flex", flexDirection: "column", gap: 12 }}
              >
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <input
                    id="rag-question-input"
                    className="input input-grow"
                    type="text"
                    placeholder="Formule una pregunta de auditoría sobre contratos, sobrecostos, consorcios o sanciones PACO..."
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                  />
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={ragLoading || question.trim().length < 3}
                    id="rag-submit-btn"
                  >
                    {ragLoading ? "Auditando..." : "Consultar Evidencia"}
                  </button>
                </div>

                <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                  <select
                    className="select"
                    value={ragDept}
                    onChange={(e) => setRagDept(e.target.value)}
                  >
                    <option value="">Departamento: Todos</option>
                    {departments.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input mono"
                    style={{ width: 170 }}
                    type="text"
                    placeholder="UNSPSC (ej. 72101500)"
                    value={ragUnspsc}
                    onChange={(e) => setRagUnspsc(e.target.value)}
                  />
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      fontSize: 12.5,
                      color: "var(--ink-secondary)",
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={ragOnlyFlagged}
                      onChange={(e) => setRagOnlyFlagged(e.target.checked)}
                    />
                    Solo contratos con alertas Red Flag
                  </label>
                </div>
              </form>

              <div className="prompt-chips">
                {PRESET_AUDIT_PROMPTS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    className={`prompt-chip ${preset.isRefusalDemo ? "refusal-demo" : ""}`}
                    onClick={() => {
                      const dept = preset.departamento ?? "";
                      const flagged = Boolean(preset.onlyFlagged);
                      setQuestion(preset.question);
                      setRagDept(dept);
                      setRagOnlyFlagged(flagged);
                      void executeRag(preset.question, dept, "", flagged);
                    }}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>
          </section>

          {ragError && <div className="alert-banner">{ragError}</div>}

          {ragResponse && (
            <section
              className={`rag-answer-box ${ragResponse.grounded ? "grounded" : "refused"}`}
              aria-live="polite"
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {ragResponse.grounded ? (
                    <span className="badge badge-ok">
                      GROUNDING VERIFICADO · {ragResponse.citations.length} CITA(S) EXACTAS
                    </span>
                  ) : (
                    <span className="badge badge-high">
                      RECHAZO SEGURO · SIN EVIDENCIA EN CAPA GOLD
                    </span>
                  )}
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                    Corte {ragResponse.dataset_version} ({ragResponse.cutoff_date})
                  </span>
                </div>
                <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-tertiary)" }}>
                  {ragResponse.latency_ms.toFixed(1)} ms
                </span>
              </div>

              {!ragResponse.grounded && ragResponse.refusal_reason && (
                <div
                  style={{
                    marginTop: 10,
                    padding: "8px 12px",
                    backgroundColor: "rgba(255,255,255,0.75)",
                    border: "1px solid var(--sev-high-border)",
                    borderRadius: "var(--radius-sm)",
                    fontSize: 12.5,
                    color: "var(--sev-high)",
                    fontWeight: 500,
                  }}
                >
                  Motivo de rechazo seguro: {ragResponse.refusal_reason}
                </div>
              )}

              <div className="rag-answer-text">{ragResponse.answer}</div>

              {ragResponse.citations.length > 0 && (
                <div className="citation-grid">
                  {ragResponse.citations.map((cit) => (
                    <div key={cit.id_contrato} className="citation-item">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <button
                          type="button"
                          className="link-id"
                          onClick={() => onOpenContract(cit.id_contrato)}
                        >
                          {cit.id_contrato}
                        </button>
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                          {cit.red_flag_rules.map((r) => (
                            <span key={r} className="badge badge-critical mono">
                              {r}
                            </span>
                          ))}
                        </div>
                      </div>
                      <div className="cell-primary" style={{ fontSize: 12.5 }}>
                        {cit.nombre_entidad}
                      </div>
                      <div className="cell-secondary">{cit.nombre_contratista}</div>
                      <div
                        className="mono"
                        style={{
                          fontSize: 12,
                          marginTop: 4,
                          display: "flex",
                          justifyContent: "space-between",
                        }}
                      >
                        <span>Total: {formatExactCop(cit.valor_total)}</span>
                        <span style={{ color: "var(--ink-secondary)" }}>
                          Adic: {formatExactCop(cit.valor_adiciones)}
                        </span>
                      </div>
                      <div className="mono" style={{ fontSize: 11, color: "var(--ink-tertiary)" }}>
                        {cit.dataset_version} · {shortHash(cit.lineage_hash)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <form className="filter-bar" onSubmit={(e) => void executeHybridSearch(e)}>
            <input
              id="hybrid-query-input"
              className="input input-grow"
              type="search"
              placeholder="Consulta semántica (ej. rehabilitación malla vial adiciones, telemedicina, alimentación escolar)..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <select
              className="select"
              value={hybridDept}
              onChange={(e) => setHybridDept(e.target.value)}
            >
              <option value="">Todos los departamentos</option>
              {departments.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
            <input
              className="input mono"
              style={{ width: 135 }}
              type="text"
              placeholder="DIVIPOLA (05001)"
              value={hybridDivipola}
              onChange={(e) => setHybridDivipola(e.target.value)}
            />
            <input
              className="input mono"
              style={{ width: 165 }}
              type="text"
              placeholder="Mín COP (100000000.00)"
              value={hybridMinValor}
              onChange={(e) => setHybridMinValor(e.target.value)}
            />
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                fontSize: 12.5,
                color: "var(--ink-secondary)",
              }}
            >
              <input
                type="checkbox"
                checked={hybridOnlyFlagged}
                onChange={(e) => setHybridOnlyFlagged(e.target.checked)}
              />
              Solo con alertas
            </label>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={hybridLoading || searchQuery.trim().length < 2}
              id="hybrid-submit-btn"
            >
              {hybridLoading ? "Buscando..." : "Buscar"}
            </button>
          </form>

          {hybridError && <div className="alert-banner">{hybridError}</div>}

          {hybridResponse && (
            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">
                  Resultados Híbridos ({hybridResponse.hits.length} de {hybridResponse.total_candidates} candidatos filtrados)
                </h2>
                <span className="panel-meta mono">
                  Latencia: {hybridResponse.latency_ms.toFixed(1)} ms
                </span>
              </div>
              {hybridResponse.hits.length === 0 ? (
                <div className="state-banner">
                  Sin coincidencias relevantes para esta consulta y filtros estructurados.
                </div>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Contrato y Objeto</th>
                        <th>Entidad / Contratista</th>
                        <th className="right">Valor Total COP</th>
                        <th style={{ width: 230 }}>Descomposición de Score</th>
                      </tr>
                    </thead>
                    <tbody>
                      {hybridResponse.hits.map((hit) => (
                        <tr
                          key={hit.id_contrato}
                          className="clickable"
                          onClick={() => onOpenContract(hit.id_contrato)}
                        >
                          <td style={{ maxWidth: 420 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                              <button
                                type="button"
                                className="link-id"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onOpenContract(hit.id_contrato);
                                }}
                              >
                                {hit.id_contrato}
                              </button>
                              {hit.flags_count > 0 && (
                                <span className="badge badge-critical">
                                  {hit.flags_count} alerta(s)
                                </span>
                              )}
                            </div>
                            <div style={{ fontSize: 12.5, marginTop: 4 }}>{hit.objeto_contrato}</div>
                            <div className="cell-secondary mono">
                              {hit.dataset_version} · {shortHash(hit.lineage_hash)}
                            </div>
                          </td>
                          <td>
                            <div className="cell-primary">{hit.nombre_entidad}</div>
                            <div className="cell-secondary">{hit.nombre_contratista}</div>
                            <div className="cell-secondary">
                              {hit.departamento}
                              {hit.modalidad_contratacion ? ` · ${hit.modalidad_contratacion}` : ""}
                            </div>
                          </td>
                          <td className="right mono" style={{ fontWeight: 600 }}>
                            {formatExactCop(hit.valor_total)}
                          </td>
                          <td>
                            <div className="score-bar-row">
                              <span style={{ width: 70 }}>Total</span>
                              <div className="bar-track" style={{ flex: 1 }}>
                                <div
                                  className="bar-fill"
                                  style={{ width: `${Math.min(100, Math.round(hit.score * 100))}%` }}
                                />
                              </div>
                              <span className="mono" style={{ width: 40, textAlign: "right", fontWeight: 600 }}>
                                {hit.score.toFixed(2)}
                              </span>
                            </div>
                            <div className="score-bar-row" style={{ marginTop: 4 }}>
                              <span style={{ width: 70 }}>Semántico</span>
                              <div className="bar-track" style={{ flex: 1 }}>
                                <div
                                  className="bar-fill slate"
                                  style={{
                                    width: `${Math.min(100, Math.round(hit.semantic_score * 100))}%`,
                                  }}
                                />
                              </div>
                              <span className="mono" style={{ width: 40, textAlign: "right" }}>
                                {hit.semantic_score.toFixed(2)}
                              </span>
                            </div>
                            <div className="score-bar-row" style={{ marginTop: 4 }}>
                              <span style={{ width: 70 }}>Boost Est.</span>
                              <div className="bar-track" style={{ flex: 1 }}>
                                <div
                                  className="bar-fill risk"
                                  style={{
                                    width: `${Math.min(100, Math.round(hit.structured_boost * 250))}%`,
                                  }}
                                />
                              </div>
                              <span className="mono" style={{ width: 40, textAlign: "right" }}>
                                +{hit.structured_boost.toFixed(2)}
                              </span>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
