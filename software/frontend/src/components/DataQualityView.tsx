import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { DataQualityResponse, ProfileTarget } from "../types/api";
import { scoreToPercent } from "../utils/format";

interface DataQualityViewProps {
  onOpenProfile: (target: ProfileTarget) => void;
}

function ruleBadge(status: string): string {
  switch (status.toUpperCase()) {
    case "PASS":
      return "badge badge-ok";
    case "WARN":
      return "badge badge-high";
    default:
      return "badge badge-critical";
  }
}

export function DataQualityView({ onOpenProfile }: DataQualityViewProps) {
  const [data, setData] = useState<DataQualityResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiClient
      .getDataQuality()
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Error cargando Monitor de Calidad PPDS"
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const totalSentinels =
    data?.by_source.reduce((acc, s) => acc + s.sentinel_or_null_count, 0) ?? 0;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Monitor de Calidad de Datos SECOP (Estándar PPDS)</h1>
          <p className="page-subtitle">
            Auditoría automática de reglas de negocio inspirada en el European Public Procurement Data Space (PPDS): ceros iniciales, DIAN DV, exactitud decimal y cuarentena.
          </p>
        </div>
        {data && (
          <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
            Corte {data.dataset_version} · {data.cutoff_date}
          </div>
        )}
      </div>

      {error && <div className="alert-banner">{error}</div>}
      {loading && !data && (
        <div className="state-banner">Evaluando reglas PPDS de calidad sobre capa Gold...</div>
      )}

      {data && (
        <>
          <section className="kpi-strip">
            <div className="kpi-cell">
              <span className="kpi-label">Puntaje Global de Calidad PPDS</span>
              <span className="kpi-value accent-teal">{data.global_quality_score}%</span>
              <span className="kpi-detail">Promedio ponderado sobre 5 reglas de negocio</span>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">Registros Gold Auditados</span>
              <span className="kpi-value">{data.total_records.toLocaleString("es-CO")}</span>
              <span className="kpi-detail">{data.by_source.length} fuente(s) SECOP / TVEC</span>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">Registros en Cuarentena</span>
              <span
                className={`kpi-value ${data.total_quarantined > 0 ? "accent-risk" : ""}`}
              >
                {data.total_quarantined.toLocaleString("es-CO")}
              </span>
              <span className="kpi-detail">Aislados antes de promover a capa Gold</span>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">Nulos / Centinelas Detectados</span>
              <span className="kpi-value">{totalSentinels.toLocaleString("es-CO")}</span>
              <span className="kpi-detail">
                {data.business_rules.filter((r) => r.status === "PASS").length} de{" "}
                {data.business_rules.length} reglas en PASS
              </span>
            </div>
          </section>

          {/* 5 Explicit PPDS Data Quality Business Rules */}
          <section className="panel" style={{ marginBottom: 20 }}>
            <div className="panel-header">
              <h2 className="panel-title">
                Reglas de Negocio de Calidad de Datos (PPDS Business Rules)
              </h2>
              <span className="panel-meta">Umbral PASS ≥ 95.00% · WARN ≥ 80.00%</span>
            </div>
            <div className="panel-body">
              <div className="dq-rules-grid">
                {data.business_rules.map((rule) => {
                  const pct = scoreToPercent(rule.pass_rate_pct);
                  return (
                    <div key={rule.rule_id} className="dq-rule-card">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span className="mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                          {rule.rule_id}
                        </span>
                        <span className={ruleBadge(rule.status)}>
                          {rule.status} · {rule.pass_rate_pct}%
                        </span>
                      </div>
                      <div style={{ fontWeight: 600, fontSize: 13, marginTop: 6 }}>
                        {rule.name}
                      </div>
                      <p style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 4 }}>
                        {rule.description}
                      </p>
                      <div className="bar-track" style={{ marginTop: 10 }}>
                        <div
                          className="bar-fill"
                          style={{
                            width: `${Math.max(2, pct)}%`,
                            backgroundColor:
                              rule.status === "PASS"
                                ? "var(--status-ok)"
                                : rule.status === "WARN"
                                  ? "var(--sev-high)"
                                  : "var(--sev-critical)",
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>

          {/* Source & Buyer Completeness Tables */}
          <div className="grid-two" style={{ gridTemplateColumns: "1fr 1.25fr" }}>
            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Calidad por Fuente SECOP / TVEC</h2>
                <span className="panel-meta mono">{data.by_source.length} fuentes</span>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Fuente</th>
                      <th className="right">Reg.</th>
                      <th className="right">Compl.</th>
                      <th className="right">DIAN DV</th>
                      <th className="right">Ceros</th>
                      <th className="right">Score</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.by_source.map((src) => (
                      <tr key={src.metric_id}>
                        <td>
                          <div className="cell-primary">{src.scope_label}</div>
                          <div className="cell-secondary mono">
                            Centinelas: {src.sentinel_or_null_count} · Cuar.: {src.quarantine_count}
                          </div>
                        </td>
                        <td className="right mono">{src.total_records}</td>
                        <td className="right mono">{src.completeness_pct}%</td>
                        <td className="right mono">{src.valid_dian_dv_pct}%</td>
                        <td className="right mono">{src.leading_zeros_preserved_pct}%</td>
                        <td className="right mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                          {src.overall_quality_score}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Calidad por Entidad Compradora</h2>
                <span className="panel-meta">Clic en una entidad para ver su Perfil 360°</span>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Entidad Estatal</th>
                      <th className="right">Reg.</th>
                      <th className="right">Compl.</th>
                      <th className="right">Dec. Exacto</th>
                      <th className="right">Score PPDS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.by_buyer.map((b) => (
                      <tr
                        key={b.metric_id}
                        className="clickable"
                        onClick={() => onOpenProfile({ type: "buyer", id: b.scope_key })}
                      >
                        <td>
                          <button
                            type="button"
                            className="link-id"
                            style={{ fontFamily: "var(--font-sans)", fontSize: 12.5 }}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenProfile({ type: "buyer", id: b.scope_key });
                            }}
                          >
                            {b.scope_label}
                          </button>
                          <div className="cell-secondary mono">NIT {b.scope_key}</div>
                        </td>
                        <td className="right mono">{b.total_records}</td>
                        <td className="right mono">{b.completeness_pct}%</td>
                        <td className="right mono">{b.exact_decimal_pct}%</td>
                        <td className="right mono" style={{ fontWeight: 700 }}>
                          {b.overall_quality_score}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
