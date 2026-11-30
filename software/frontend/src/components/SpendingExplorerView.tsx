import { useEffect, useMemo, useState } from "react";
import { apiClient } from "../api/client";
import type {
  ExecutiveSummary,
  ProfileTarget,
  RiskTier,
  SpendingDimension,
  SpendingExplorerResponse,
} from "../types/api";
import {
  decimalToCentavos,
  formatCompactCop,
  formatExactCop,
  ratioPercent,
  scoreToPercent,
} from "../utils/format";
import { ColombiaMapSvg } from "./ColombiaMapSvg";
import { SeverityBadge } from "./SeverityBadge";

interface SpendingExplorerViewProps {
  summary: ExecutiveSummary | null;
  summaryLoading: boolean;
  summaryError: string | null;
  onFilterContractsByDepartment: (departamento: string) => void;
  onSelectSeverity: (severity: RiskTier) => void;
  onOpenProfile: (target: ProfileTarget) => void;
}

const DIMENSIONS: { id: SpendingDimension; label: string }[] = [
  { id: "sector", label: "Sector Económico" },
  { id: "departamento", label: "Departamento" },
  { id: "entidad", label: "Entidad Compradora" },
  { id: "modalidad", label: "Modalidad" },
  { id: "region", label: "Región" },
];

const TREEMAP_PALETTE = [
  "#0F4C5C",
  "#1E3A5F",
  "#1E6B7B",
  "#2F5D7C",
  "#3E7B87",
  "#475569",
  "#5D737E",
  "#708090",
];

export function SpendingExplorerView({
  summary,
  summaryLoading,
  summaryError,
  onFilterContractsByDepartment,
  onSelectSeverity,
  onOpenProfile,
}: SpendingExplorerViewProps) {
  const [dimension, setDimension] = useState<SpendingDimension>("sector");
  const [selectedDept, setSelectedDept] = useState<string>("");
  const [selectedSector, setSelectedSector] = useState<string>("");

  const [explorer, setExplorer] = useState<SpendingExplorerResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);

    apiClient
      .getSpendingExplorer({
        dimension,
        departamento: selectedDept || undefined,
        sector: selectedSector || undefined,
      })
      .then((res) => {
        if (active) setExplorer(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error ? err.message : "Error consultando Explorador de Gasto"
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [dimension, selectedDept, selectedSector]);

  const maxNodeVal = useMemo(() => {
    if (!explorer) return 0n;
    return explorer.nodes.reduce((acc, n) => {
      const v = decimalToCentavos(n.total_value_cop);
      return v > acc ? v : acc;
    }, 0n);
  }, [explorer]);

  const handleNodeClick = (key: string, label: string) => {
    if (dimension === "entidad") {
      onOpenProfile({ type: "buyer", id: key });
      return;
    }
    if (dimension === "departamento") {
      setSelectedDept((prev) => (prev === label ? "" : label));
      return;
    }
    if (dimension === "sector") {
      setSelectedSector((prev) => (prev === label ? "" : label));
      return;
    }
  };

  if (summaryLoading && !summary && loading) {
    return <div className="state-banner">Cargando Explorador de Gasto y Mapa de Colombia...</div>;
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Gasto Público y Mapa Territorial de Colombia</h1>
          <p className="page-subtitle">
            Explorador jerárquico estilo USAspending.gov + coropleta DIVIPOLA sobre la capa Gold con exactitud financiera DECIMAL(18,2).
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {selectedDept && (
            <button
              type="button"
              className="pill-btn active"
              onClick={() => setSelectedDept("")}
            >
              Depto: {selectedDept} ×
            </button>
          )}
          {selectedSector && (
            <button
              type="button"
              className="pill-btn active"
              onClick={() => setSelectedSector("")}
            >
              Sector: {selectedSector} ×
            </button>
          )}
          {selectedDept && (
            <button
              type="button"
              className="btn"
              onClick={() => onFilterContractsByDepartment(selectedDept)}
            >
              Ver contratos en {selectedDept} →
            </button>
          )}
        </div>
      </div>

      {(summaryError || error) && (
        <div className="alert-banner">{summaryError || error}</div>
      )}

      {/* Executive KPI Strip */}
      {summary && (
        <section className="kpi-strip" aria-label="Indicadores ejecutivos de contratación">
          <div className="kpi-cell">
            <span className="kpi-label">Contratos Gold ({selectedDept || selectedSector ? "Filtro" : "Total"})</span>
            <span className="kpi-value">
              {(explorer?.total_contracts ?? summary.total_contracts).toLocaleString("es-CO")}
            </span>
            <span className="kpi-detail">
              {summary.contracts_with_flags.toLocaleString("es-CO")} con alerta · {summary.total_entities_resolved.toLocaleString("es-CO")} entidades resueltas
            </span>
          </div>

          <div className="kpi-cell">
            <span className="kpi-label">Valor Contratado (COP)</span>
            <span
              className="kpi-value accent-teal"
              title={formatExactCop(explorer?.total_value_cop ?? summary.total_value_cop)}
            >
              {formatCompactCop(explorer?.total_value_cop ?? summary.total_value_cop)}
            </span>
            <span className="kpi-detail mono">
              {formatExactCop(explorer?.total_value_cop ?? summary.total_value_cop)}
            </span>
          </div>

          <div className="kpi-cell">
            <span className="kpi-label">Alertas Red Flag (Ley 80/1150)</span>
            <span className="kpi-value accent-risk">
              {summary.total_red_flags.toLocaleString("es-CO")}
            </span>
            <span className="kpi-detail">
              Adiciones totales:{" "}
              <span className="mono">{formatCompactCop(summary.total_additions_cop)}</span>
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
              {formatExactCop(summary.value_at_risk_cop)}
            </span>
          </div>
        </section>
      )}

      {/* Main Grid: Spending Explorer Treemap (Left) + Colombia Interactive Map (Right) */}
      <div className="grid-two">
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2 className="panel-title">Explorador Jerárquico del Gasto (Treemap)</h2>
              <div className="panel-meta">
                {dimension === "entidad"
                  ? "Clic en una entidad compradora para abrir su Perfil 360°"
                  : dimension === "sector" || dimension === "departamento"
                    ? "Clic en un bloque para filtrar el mapa y el desglose"
                    : "Distribución proporcional exacta DECIMAL(18,2)"}
              </div>
            </div>
            <div className="segmented" role="tablist" aria-label="Dimensión del gasto">
              {DIMENSIONS.map((d) => (
                <button
                  key={d.id}
                  type="button"
                  role="tab"
                  aria-selected={dimension === d.id}
                  className={dimension === d.id ? "active" : ""}
                  onClick={() => setDimension(d.id)}
                >
                  {d.label}
                </button>
              ))}
            </div>
          </div>

          <div className="panel-body">
            {loading && !explorer ? (
              <div className="state-banner">Calculando jerarquía del gasto...</div>
            ) : !explorer || explorer.nodes.length === 0 ? (
              <div className="state-banner">Sin registros para los filtros seleccionados.</div>
            ) : (
              <>
                {/* Proportional Treemap Grid */}
                <div className="treemap-grid" role="list" aria-label="Bloques proporcionales de gasto">
                  {explorer.nodes.slice(0, 8).map((node, idx) => {
                    const share = Math.max(8, Math.round(scoreToPercent(node.share_pct)));
                    const bg = TREEMAP_PALETTE[idx % TREEMAP_PALETTE.length];
                    const clickable =
                      dimension === "entidad" ||
                      dimension === "departamento" ||
                      dimension === "sector";
                    return (
                      <button
                        key={node.key}
                        type="button"
                        className="treemap-tile"
                        style={{
                          flexGrow: share,
                          flexBasis: share >= 35 ? "44%" : share >= 20 ? "30%" : "22%",
                          backgroundColor: bg,
                          cursor: clickable ? "pointer" : "default",
                        }}
                        onClick={() => handleNodeClick(node.key, node.label)}
                        title={`${node.label} · Exacto ${formatExactCop(node.total_value_cop)} (${node.share_pct}%) · ${node.flags_count} alertas`}
                      >
                        <div className="treemap-tile-top">
                          <span className="treemap-tile-label">{node.label}</span>
                          <span className="treemap-tile-share mono">{node.share_pct}%</span>
                        </div>
                        <div className="treemap-tile-value mono">
                          {formatCompactCop(node.total_value_cop)}
                        </div>
                        <div className="treemap-tile-meta mono">
                          {node.contracts} contr. · {node.flags_count} alertas
                        </div>
                      </button>
                    );
                  })}
                </div>

                {/* Detailed Ranking Bars */}
                <div className="chart-list" style={{ marginTop: 18 }}>
                  {explorer.nodes.map((node) => {
                    const widthPct = ratioPercent(
                      decimalToCentavos(node.total_value_cop),
                      maxNodeVal
                    );
                    return (
                      <div
                        key={node.key}
                        className="chart-row"
                        role="button"
                        tabIndex={0}
                        onClick={() => handleNodeClick(node.key, node.label)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            handleNodeClick(node.key, node.label);
                          }
                        }}
                        title={`Exacto: ${formatExactCop(node.total_value_cop)} (${node.share_pct}%)`}
                      >
                        <div className="chart-row-label">
                          <span className="chart-row-name">{node.label}</span>
                          <span className="chart-row-sub mono">
                            {node.sublabel ? `${node.sublabel} · ` : ""}
                            {node.contracts} contr. · {node.flags_count} alertas
                          </span>
                        </div>
                        <div className="bar-track">
                          <div
                            className="bar-fill"
                            style={{ width: `${Math.max(widthPct, 2)}%` }}
                          />
                        </div>
                        <div className="chart-row-value">
                          <div>{formatCompactCop(node.total_value_cop)}</div>
                          <div style={{ fontSize: 10.5, color: "var(--ink-tertiary)" }}>
                            {node.share_pct}%
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2 className="panel-title">Mapa Departamental DIVIPOLA</h2>
                <div className="panel-meta">
                  Gasto contratado, alertas y Buena Contratación
                </div>
              </div>
              {selectedDept && (
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => setSelectedDept("")}
                >
                  Mostrar todo el país
                </button>
              )}
            </div>
            <div className="panel-body">
              <ColombiaMapSvg
                departments={explorer?.map_departments ?? []}
                selectedDepartment={selectedDept}
                onSelectDepartment={(dept) => setSelectedDept(dept)}
              />
            </div>
          </section>

          {summary && (
            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Severidad de Alertas Ley 80/1150</h2>
                <span className="panel-meta">Clic para abrir Consola</span>
              </div>
              <div className="panel-body">
                <div className="chart-list">
                  {summary.by_severity.map((sev) => {
                    const pct = Math.round(
                      (sev.count / Math.max(1, summary.total_red_flags)) * 100
                    );
                    const tier = sev.severity.toUpperCase() as RiskTier;
                    return (
                      <div
                        key={sev.severity}
                        className="chart-row"
                        style={{ gridTemplateColumns: "110px minmax(0, 1fr) 80px" }}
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
                            className="bar-fill"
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
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
