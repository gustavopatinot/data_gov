import { useEffect, useMemo, useState } from "react";
import { apiClient } from "../api/client";
import type { MarketsAnalysisResponse, ProfileTarget } from "../types/api";
import {
  formatCompactCop,
  formatExactCop,
  hhiTierLabel,
  scoreToPercent,
} from "../utils/format";

interface MarketsViewProps {
  onOpenProfile: (target: ProfileTarget) => void;
}

function hhiBadgeClass(tier: string): string {
  switch (tier.toUpperCase()) {
    case "HIGH_CONCENTRATION":
      return "badge badge-critical";
    case "MODERATE_CONCENTRATION":
      return "badge badge-high";
    default:
      return "badge badge-ok";
  }
}

export function MarketsView({ onOpenProfile }: MarketsViewProps) {
  const [data, setData] = useState<MarketsAnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tierFilter, setTierFilter] = useState<string>("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiClient
      .getMarketsAnalysis()
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Error cargando análisis de mercados UNSPSC"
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

  const filteredSectors = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.sectors.filter((s) => {
      if (tierFilter && s.hhi_tier.toUpperCase() !== tierFilter) return false;
      if (!q) return true;
      return (
        s.codigo_unspsc.toLowerCase().includes(q) ||
        s.descripcion_unspsc.toLowerCase().includes(q) ||
        s.sector.toLowerCase().includes(q) ||
        s.top_supplier_name.toLowerCase().includes(q)
      );
    });
  }, [data, tierFilter, query]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Análisis de Mercados Públicos y Concentración HHI</h1>
          <p className="page-subtitle">
            Metodología Opentender Market Analysis por clasificación UNSPSC: Índice Herfindahl-Hirschman (HHI), CR4, oferente único y contratación directa.
          </p>
        </div>
        {data && (
          <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
            {data.sectors.length} mercados UNSPSC · Corte {data.cutoff_date}
          </div>
        )}
      </div>

      {error && <div className="alert-banner">{error}</div>}

      {data && (
        <section className="kpi-strip">
          <div className="kpi-cell">
            <span className="kpi-label">HHI Promedio Mercados</span>
            <span className="kpi-value accent-teal">{data.avg_hhi}</span>
            <span className="kpi-detail">Escala 0 – 10.000 (&gt;2.500 alta concentración)</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Oferente Único Promedio</span>
            <span className="kpi-value accent-risk">{data.avg_single_bidder_pct}%</span>
            <span className="kpi-detail">Procesos con ≤ 1 proponente evaluado</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Contratación Directa Prom.</span>
            <span className="kpi-value">{data.avg_direct_contracting_pct}%</span>
            <span className="kpi-detail">Sin competencia abierta en el mercado</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Mercados Alta Concentración</span>
            <span className="kpi-value accent-risk">
              {data.sectors.filter((s) => s.hhi_tier === "HIGH_CONCENTRATION").length}
            </span>
            <span className="kpi-detail">De {data.sectors.length} mercados UNSPSC analizados</span>
          </div>
        </section>
      )}

      <div className="filter-bar" style={{ justifyContent: "space-between" }}>
        <div className="pill-row">
          {[
            { id: "", label: "Todos los mercados" },
            { id: "HIGH_CONCENTRATION", label: "Alta Concentración (≥2500)" },
            { id: "MODERATE_CONCENTRATION", label: "Moderada (1500–2499)" },
            { id: "COMPETITIVE", label: "Competitivos (<1500)" },
          ].map((opt) => (
            <button
              key={opt.id || "all"}
              type="button"
              className={`pill-btn ${tierFilter === opt.id ? "active" : ""}`}
              onClick={() => setTierFilter(opt.id)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <input
          className="input"
          style={{ minWidth: 240 }}
          type="search"
          placeholder="Filtrar UNSPSC, sector o proveedor..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <section className="panel">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Mercado UNSPSC / Sector</th>
                <th className="right">Volumen COP</th>
                <th style={{ width: 200 }}>Índice HHI (0–10.000)</th>
                <th className="right">CR4 / Único Of.</th>
                <th className="right">Directa / UT</th>
                <th>Proveedor Dominante</th>
                <th className="right">Buena Contr.</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={7} className="state-banner">
                    Calculando índices HHI y estructura competitiva...
                  </td>
                </tr>
              )}
              {!loading && filteredSectors.length === 0 && (
                <tr>
                  <td colSpan={7} className="state-banner">
                    Sin mercados UNSPSC coincidentes.
                  </td>
                </tr>
              )}
              {!loading &&
                filteredSectors.map((sec) => {
                  const hhiWidth = Math.min(
                    100,
                    Math.max(4, Math.round(Number(sec.hhi_index) / 100))
                  );
                  const hhiColor =
                    sec.hhi_tier === "HIGH_CONCENTRATION"
                      ? "var(--sev-critical)"
                      : sec.hhi_tier === "MODERATE_CONCENTRATION"
                        ? "var(--sev-high)"
                        : "var(--status-ok)";
                  return (
                    <tr key={sec.codigo_unspsc}>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <span className="mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                            {sec.codigo_unspsc}
                          </span>
                          <span className="badge badge-slate">{sec.sector}</span>
                        </div>
                        <div className="cell-primary" style={{ fontSize: 12.5, marginTop: 2 }}>
                          {sec.descripcion_unspsc}
                        </div>
                        <div className="cell-secondary mono">
                          {sec.total_contratos} contr. · {sec.unique_buyers} comprador(es) · {sec.unique_suppliers} proveedor(es)
                        </div>
                      </td>

                      <td className="right mono" title={formatExactCop(sec.valor_total_cop)}>
                        <div style={{ fontWeight: 600 }}>{formatCompactCop(sec.valor_total_cop)}</div>
                        <div className="cell-secondary">{formatExactCop(sec.valor_total_cop)}</div>
                      </td>

                      <td>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                          <span className="mono" style={{ fontWeight: 700 }}>
                            {sec.hhi_index}
                          </span>
                          <span className={hhiBadgeClass(sec.hhi_tier)}>
                            {hhiTierLabel(sec.hhi_tier)}
                          </span>
                        </div>
                        <div className="bar-track" style={{ marginTop: 6 }}>
                          <div
                            className="bar-fill"
                            style={{ width: `${hhiWidth}%`, backgroundColor: hhiColor }}
                          />
                        </div>
                      </td>

                      <td className="right mono">
                        <div>CR4: {sec.top4_share_pct}%</div>
                        <div
                          className="cell-secondary"
                          style={{
                            color:
                              scoreToPercent(sec.single_bidder_pct) >= 50
                                ? "var(--sev-critical)"
                                : "var(--ink-secondary)",
                          }}
                        >
                          1 oferente: {sec.single_bidder_pct}%
                        </div>
                      </td>

                      <td className="right mono">
                        <div>Dir: {sec.direct_contracting_pct}%</div>
                        <div className="cell-secondary">UT: {sec.consortium_share_pct}%</div>
                      </td>

                      <td>
                        {sec.top_supplier_name ? (
                          <button
                            type="button"
                            className="link-id"
                            style={{ fontFamily: "var(--font-sans)", fontSize: 12.5 }}
                            onClick={() =>
                              onOpenProfile({
                                type: "supplier",
                                id: sec.top_supplier_entity_id,
                              })
                            }
                          >
                            {sec.top_supplier_name}
                          </button>
                        ) : (
                          "—"
                        )}
                        <div className="cell-secondary mono">{sec.top_supplier_entity_id}</div>
                      </td>

                      <td className="right mono" style={{ fontWeight: 700 }}>
                        {sec.avg_good_procurement_score}
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
