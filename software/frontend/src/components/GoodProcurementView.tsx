import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type {
  GoodProcurementResponse,
  GoodProcurementWeights,
  ProfileTarget,
} from "../types/api";
import { formatCompactCop, formatExactCop, scoreToPercent } from "../utils/format";

interface GoodProcurementViewProps {
  onOpenProfile: (target: ProfileTarget) => void;
}

const DEFAULT_WEIGHTS: GoodProcurementWeights = {
  w_transparency: 50,
  w_integrity: 50,
  w_rf001: 1.0,
  w_rf002: 1.5,
  w_rf003: 1.0,
  w_rf004: 2.0,
  w_rf005: 1.0,
};

function scoreBadgeClass(scoreStr: string): string {
  const val = scoreToPercent(scoreStr);
  if (val >= 75) return "badge badge-ok";
  if (val >= 50) return "badge badge-high";
  return "badge badge-critical";
}

export function GoodProcurementView({ onOpenProfile }: GoodProcurementViewProps) {
  const [weights, setWeights] = useState<GoodProcurementWeights>(DEFAULT_WEIGHTS);
  const [data, setData] = useState<GoodProcurementResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError(null);
      apiClient
        .getGoodProcurementScores(weights)
        .then((res) => {
          if (active) setData(res);
        })
        .catch((err: unknown) => {
          if (active) {
            setError(
              err instanceof Error
                ? err.message
                : "Error recalculando Índice de Buena Contratación"
            );
          }
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 120);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [weights]);

  const updateWeight = (key: keyof GoodProcurementWeights, val: number) => {
    setWeights((prev) => {
      if (key === "w_transparency") {
        return { ...prev, w_transparency: val, w_integrity: 100 - val };
      }
      if (key === "w_integrity") {
        return { ...prev, w_integrity: val, w_transparency: 100 - val };
      }
      return { ...prev, [key]: val };
    });
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Índice de Buena Contratación Colombia</h1>
          <p className="page-subtitle">
            Puntaje compuesto estilo Opentender (Transparencia + Integridad Ley 80/1150) con recalibración interactiva exacta DECIMAL(18,2) en tiempo real.
          </p>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn"
            onClick={() => setWeights(DEFAULT_WEIGHTS)}
          >
            Balanceado 50/50
          </button>
          <button
            type="button"
            className="btn"
            onClick={() =>
              setWeights({
                ...DEFAULT_WEIGHTS,
                w_transparency: 20,
                w_integrity: 80,
                w_rf004: 3.5,
              })
            }
          >
            Foco Anticorrupción
          </button>
          <button
            type="button"
            className="btn"
            onClick={() =>
              setWeights({
                ...DEFAULT_WEIGHTS,
                w_transparency: 80,
                w_integrity: 20,
              })
            }
          >
            Foco Transparencia
          </button>
        </div>
      </div>

      {error && <div className="alert-banner">{error}</div>}

      {data && (
        <section className="kpi-strip">
          <div className="kpi-cell">
            <span className="kpi-label">Índice Promedio Nacional</span>
            <span className="kpi-value accent-teal">{data.avg_good_procurement_score} / 100</span>
            <span className="kpi-detail">{data.buyers.length} entidades compradoras evaluadas</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Transparencia Promedio</span>
            <span className="kpi-value">{data.avg_transparency_score}</span>
            <span className="kpi-detail mono">Peso activo: {weights.w_transparency}%</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Integridad Promedio</span>
            <span className="kpi-value">{data.avg_integrity_score}</span>
            <span className="kpi-detail mono">Peso activo: {weights.w_integrity}%</span>
          </div>
          <div className="kpi-cell">
            <span className="kpi-label">Estado de Recálculo</span>
            <span className="kpi-value" style={{ fontSize: 18 }}>
              {loading ? "Recalculando..." : "Exacto Decimal"}
            </span>
            <span className="kpi-detail mono">Corte {data.cutoff_date}</span>
          </div>
        </section>
      )}

      {/* Interactive Sliders Panel */}
      <section className="panel" style={{ marginBottom: 20 }}>
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Calibrador Interactivo de Pesos (Transparencia vs. Integridad &amp; Reglas RF)</h2>
            <div className="panel-meta">
              Ajuste los deslizadores para simular cómo cambian los rankings de las entidades estatales
            </div>
          </div>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setWeights(DEFAULT_WEIGHTS)}
          >
            Restablecer valores por defecto
          </button>
        </div>
        <div className="panel-body">
          <div className="sliders-grid">
            <div className="slider-card">
              <div className="slider-header">
                <span>Balance Transparencia / Integridad</span>
                <span className="mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                  {weights.w_transparency}% / {weights.w_integrity}%
                </span>
              </div>
              <input
                id="slider-transparency"
                type="range"
                min={0}
                max={100}
                step={5}
                value={weights.w_transparency}
                onChange={(e) => updateWeight("w_transparency", Number(e.target.value))}
              />
              <div className="slider-caption">
                Izquierda = 100% Integridad · Derecha = 100% Transparencia
              </div>
            </div>

            {(
              [
                { key: "w_rf001", label: "Peso RF-001 (Adiciones / Fracc.)" },
                { key: "w_rf002", label: "Peso RF-002 (Fraccionamiento)" },
                { key: "w_rf003", label: "Peso RF-003 (Único Oferente)" },
                { key: "w_rf004", label: "Peso RF-004 (Sanción PACO)" },
                { key: "w_rf005", label: "Peso RF-005 (Concentración)" },
              ] as const
            ).map((item) => (
              <div key={item.key} className="slider-card">
                <div className="slider-header">
                  <span>{item.label}</span>
                  <span className="mono" style={{ fontWeight: 700 }}>
                    {weights[item.key].toFixed(1)}×
                  </span>
                </div>
                <input
                  id={`slider-${item.key}`}
                  type="range"
                  min={0}
                  max={5}
                  step={0.5}
                  value={weights[item.key]}
                  onChange={(e) => updateWeight(item.key, Number(e.target.value))}
                />
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Buyer Leaderboard */}
      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Ranking de Entidades Compradoras Estatales</h2>
          <span className="panel-meta">Haga clic en una entidad para abrir su Perfil 360°</span>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Entidad Compradora</th>
                <th className="right">Volumen COP</th>
                <th style={{ width: 170 }}>Buena Contratación</th>
                <th className="right">Transparencia</th>
                <th className="right">Integridad</th>
                <th className="right">Comp. Abierta / Multi-Of.</th>
                <th className="right">Tasas RF-001..005</th>
              </tr>
            </thead>
            <tbody>
              {!data && loading && (
                <tr>
                  <td colSpan={8} className="state-banner">
                    Cargando puntajes de Buena Contratación...
                  </td>
                </tr>
              )}
              {data?.buyers.map((buyer, idx) => (
                <tr
                  key={buyer.nit_entidad_norm}
                  className="clickable"
                  onClick={() => onOpenProfile({ type: "buyer", id: buyer.nit_entidad_norm })}
                >
                  <td className="mono" style={{ color: "var(--ink-tertiary)", fontWeight: 600 }}>
                    {idx + 1}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="link-id"
                      style={{ fontFamily: "var(--font-sans)", fontSize: 13 }}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenProfile({ type: "buyer", id: buyer.nit_entidad_norm });
                      }}
                    >
                      {buyer.nombre_entidad}
                    </button>
                    <div className="cell-secondary mono">
                      NIT {buyer.nit_entidad_norm} · {buyer.municipio}, {buyer.departamento} ({buyer.codigo_divipola})
                    </div>
                  </td>

                  <td className="right mono" title={formatExactCop(buyer.valor_total_cop)}>
                    <div style={{ fontWeight: 600 }}>{formatCompactCop(buyer.valor_total_cop)}</div>
                    <div className="cell-secondary">{buyer.total_contratos} contrato(s)</div>
                  </td>

                  <td>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span className="mono" style={{ fontWeight: 700, fontSize: 13.5 }}>
                        {buyer.good_procurement_score}
                      </span>
                      <span className={scoreBadgeClass(buyer.good_procurement_score)}>
                        {scoreToPercent(buyer.good_procurement_score) >= 75
                          ? "Óptimo"
                          : scoreToPercent(buyer.good_procurement_score) >= 50
                            ? "Observación"
                            : "Crítico"}
                      </span>
                    </div>
                    <div className="bar-track" style={{ marginTop: 5 }}>
                      <div
                        className="bar-fill"
                        style={{
                          width: `${Math.max(4, scoreToPercent(buyer.good_procurement_score))}%`,
                          backgroundColor:
                            scoreToPercent(buyer.good_procurement_score) >= 75
                              ? "var(--status-ok)"
                              : scoreToPercent(buyer.good_procurement_score) >= 50
                                ? "var(--sev-high)"
                                : "var(--sev-critical)",
                        }}
                      />
                    </div>
                  </td>

                  <td className="right mono">
                    <div style={{ fontWeight: 600 }}>{buyer.transparency_score}</div>
                    <div className="cell-secondary">Campos {buyer.pct_complete_fields}%</div>
                  </td>

                  <td className="right mono">
                    <div style={{ fontWeight: 600 }}>{buyer.integrity_score}</div>
                    <div className="cell-secondary">DV DIAN {buyer.pct_valid_dian_dv}%</div>
                  </td>

                  <td className="right mono">
                    <div>Abierta: {buyer.pct_open_competition}%</div>
                    <div className="cell-secondary">Multi-of: {buyer.pct_multi_bidder}%</div>
                  </td>

                  <td className="right mono" style={{ fontSize: 11.5 }}>
                    {[
                      ["R1", buyer.rf001_rate_pct],
                      ["R2", buyer.rf002_rate_pct],
                      ["R3", buyer.rf003_rate_pct],
                      ["R4", buyer.rf004_rate_pct],
                      ["R5", buyer.rf005_rate_pct],
                    ]
                      .filter(([, rate]) => rate !== "0.00")
                      .map(([code, rate]) => (
                        <span
                          key={code}
                          className="badge badge-critical"
                          style={{ marginLeft: 4, marginBottom: 2 }}
                        >
                          {code}: {rate}%
                        </span>
                      ))}
                    {[
                      buyer.rf001_rate_pct,
                      buyer.rf002_rate_pct,
                      buyer.rf003_rate_pct,
                      buyer.rf004_rate_pct,
                      buyer.rf005_rate_pct,
                    ].every((r) => r === "0.00") && (
                      <span className="badge badge-ok">0% alertas</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
