import { useState } from "react";
import type { ExecutiveSummary, RiskTier } from "../types/api";
import {
  decimalToCentavos,
  formatCompactCop,
  formatExactCop,
  ratioPercent,
  severityLabel,
} from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface OverviewViewProps {
  summary: ExecutiveSummary | null;
  loading: boolean;
  error: string | null;
  onSelectDepartment: (departamento: string) => void;
  onSelectSeverity: (severity: RiskTier) => void;
}

export function OverviewView({
  summary,
  loading,
  error,
  onSelectDepartment,
  onSelectSeverity,
}: OverviewViewProps) {
  const [deptMetric, setDeptMetric] = useState<"value" | "flags">("value");

  if (loading && !summary) {
    return <div className="state-banner">Cargando indicadores agregados de la capa Gold...</div>;
  }

  if (error) {
    return <div className="alert-banner">{error}</div>;
  }

  if (!summary) {
    return <div className="state-banner">Sin datos disponibles en la capa Gold.</div>;
  }

  const maxDeptValue = summary.by_department.reduce((acc, item) => {
    const val = decimalToCentavos(item.total_value_cop);
    return val > acc ? val : acc;
  }, 0n);

  const maxDeptFlags = Math.max(
    1,
    ...summary.by_department.map((d) => d.flags)
  );

  const maxModalityValue = summary.by_modality.reduce((acc, item) => {
    const val = decimalToCentavos(item.total_value_cop);
    return val > acc ? val : acc;
  }, 0n);

  const totalFlagsCount = Math.max(1, summary.total_red_flags);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Resumen Ejecutivo de Contratación Pública</h1>
          <p className="page-subtitle">
            Indicadores consolidados sobre tablas Gold precomputadas (SECOP I/II, TVEC, DIVIPOLA, UNSPSC y PACO).
          </p>
        </div>
        <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
          {summary.total_entities_resolved.toLocaleString("es-CO")} entidades resueltas · Corte {summary.cutoff_date}
        </div>
      </div>

      <section className="kpi-strip" aria-label="Indicadores clave de contratación">
        <div className="kpi-cell">
          <span className="kpi-label">Total Contratos Gold</span>
          <span className="kpi-value">{summary.total_contracts.toLocaleString("es-CO")}</span>
          <span className="kpi-detail">
            {summary.contracts_with_flags.toLocaleString("es-CO")} contratos con alerta activa
          </span>
        </div>

        <div className="kpi-cell">
          <span className="kpi-label">Valor Total Contratado (COP)</span>
          <span
            className="kpi-value accent-teal"
            title={formatExactCop(summary.total_value_cop)}
          >
            {formatCompactCop(summary.total_value_cop)}
          </span>
          <span className="kpi-detail mono">
            Exacto: {formatExactCop(summary.total_value_cop)}
          </span>
        </div>

        <div className="kpi-cell">
          <span className="kpi-label">Alertas Red Flag (Ley 80/1150)</span>
          <span className="kpi-value accent-risk">
            {summary.total_red_flags.toLocaleString("es-CO")}
          </span>
          <span className="kpi-detail">
            Adiciones acumuladas: <span className="mono">{formatCompactCop(summary.total_additions_cop)}</span>
          </span>
        </div>

        <div className="kpi-cell">
          <span className="kpi-label">Valor en Riesgo (COP)</span>
          <span
            className="kpi-value accent-risk"
            title={formatExactCop(summary.value_at_risk_cop)}
          >
            {formatCompactCop(summary.value_at_risk_cop)}
          </span>
          <span className="kpi-detail mono">
            Exacto: {formatExactCop(summary.value_at_risk_cop)}
          </span>
        </div>
      </section>

      <div className="grid-two">
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2 className="panel-title">Contratación y Riesgo por Departamento</h2>
              <div className="panel-meta">
                Haga clic en un departamento para filtrar el Explorador de Contratos
              </div>
            </div>
            <div className="segmented" role="group" aria-label="Métrica departamental">
              <button
                type="button"
                className={deptMetric === "value" ? "active" : ""}
                onClick={() => setDeptMetric("value")}
              >
                Valor COP
              </button>
              <button
                type="button"
                className={deptMetric === "flags" ? "active" : ""}
                onClick={() => setDeptMetric("flags")}
              >
                Alertas
              </button>
            </div>
          </div>
          <div className="panel-body">
            <div className="chart-list">
              {summary.by_department.map((dept) => {
                const widthPct =
                  deptMetric === "value"
                    ? ratioPercent(decimalToCentavos(dept.total_value_cop), maxDeptValue)
                    : Math.round((dept.flags / maxDeptFlags) * 100);
                return (
                  <div
                    key={`${dept.codigo_divipola_prefix}-${dept.departamento}`}
                    className="chart-row"
                    role="button"
                    tabIndex={0}
                    onClick={() => onSelectDepartment(dept.departamento)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectDepartment(dept.departamento);
                      }
                    }}
                    title={`Exacto: ${formatExactCop(dept.total_value_cop)} · ${dept.contracts} contratos · ${dept.flags} alertas`}
                  >
                    <div className="chart-row-label">
                      <span className="chart-row-name">{dept.departamento}</span>
                      <span className="chart-row-sub mono">
                        DIVIPOLA {dept.codigo_divipola_prefix}xxx · {dept.contracts} contr. · {dept.flags} alertas
                      </span>
                    </div>
                    <div className="bar-track">
                      <div
                        className={`bar-fill ${deptMetric === "flags" ? "risk" : ""}`}
                        style={{ width: `${Math.max(widthPct, 2)}%` }}
                      />
                    </div>
                    <div className="chart-row-value">
                      {deptMetric === "value"
                        ? formatCompactCop(dept.total_value_cop)
                        : `${dept.flags} alerta(s)`}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Distribución por Severidad de Alertas</h2>
              <span className="panel-meta">Clic para auditar en Consola</span>
            </div>
            <div className="panel-body">
              {summary.by_severity.length === 0 ? (
                <div className="panel-meta">Sin alertas registradas.</div>
              ) : (
                <div className="chart-list">
                  {summary.by_severity.map((sev) => {
                    const pct = Math.round((sev.count / totalFlagsCount) * 100);
                    const tier = sev.severity.toUpperCase() as RiskTier;
                    return (
                      <div
                        key={sev.severity}
                        className="chart-row"
                        style={{ gridTemplateColumns: "110px minmax(0, 1fr) 85px" }}
                        role="button"
                        tabIndex={0}
                        onClick={() => onSelectSeverity(tier)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onSelectSeverity(tier);
                          }
                        }}
                      >
                        <div>
                          <SeverityBadge severity={sev.severity} />
                        </div>
                        <div className="bar-track">
                          <div
                            className={`bar-fill ${tier === "CRITICAL" ? "risk" : tier === "HIGH" ? "" : "slate"}`}
                            style={{
                              width: `${Math.max(pct, 3)}%`,
                              backgroundColor:
                                tier === "CRITICAL"
                                  ? "var(--sev-critical)"
                                  : tier === "HIGH"
                                    ? "var(--sev-high)"
                                    : tier === "MEDIUM"
                                      ? "var(--accent-slate)"
                                      : "var(--sev-low)",
                            }}
                          />
                        </div>
                        <div className="chart-row-value">
                          {sev.count} ({pct}%)
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
              <div style={{ marginTop: 14, fontSize: 11.5, color: "var(--ink-tertiary)" }}>
                Niveles calibrados sobre reglas determinísticas RF-001 a RF-005 ({summary.by_severity.map((s) => severityLabel(s.severity)).join(", ")}).
              </div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Desglose por Modalidad de Contratación</h2>
              <span className="panel-meta mono">{summary.by_modality.length} modalidades</span>
            </div>
            <div className="panel-body">
              <div className="chart-list">
                {summary.by_modality.map((mod) => {
                  const pct = ratioPercent(decimalToCentavos(mod.total_value_cop), maxModalityValue);
                  return (
                    <div
                      key={mod.modalidad}
                      style={{ display: "flex", flexDirection: "column", gap: 4 }}
                      title={`Exacto: ${formatExactCop(mod.total_value_cop)}`}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                        <span style={{ fontWeight: 500 }}>{mod.modalidad}</span>
                        <span className="mono" style={{ fontWeight: 600 }}>
                          {formatCompactCop(mod.total_value_cop)}{" "}
                          <span style={{ color: "var(--ink-tertiary)", fontWeight: 400 }}>
                            ({mod.contracts})
                          </span>
                        </span>
                      </div>
                      <div className="bar-track">
                        <div className="bar-fill slate" style={{ width: `${Math.max(pct, 2)}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
