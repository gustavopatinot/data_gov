import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type {
  BuyerProfileResponse,
  ProfileTarget,
  SupplierProfileResponse,
} from "../types/api";
import {
  decimalToCentavos,
  entityTypeLabel,
  formatCompactCop,
  formatExactCop,
  ratioPercent,
  scoreToPercent,
} from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface ProfileDrawerProps {
  target: ProfileTarget | null;
  onClose: () => void;
  onOpenContract: (idContrato: string) => void;
  onSwitchProfile: (next: ProfileTarget) => void;
  onInspectInGraph?: (entityId: string) => void;
}

export function ProfileDrawer({
  target,
  onClose,
  onOpenContract,
  onSwitchProfile,
  onInspectInGraph,
}: ProfileDrawerProps) {
  const [buyer, setBuyer] = useState<BuyerProfileResponse | null>(null);
  const [supplier, setSupplier] = useState<SupplierProfileResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) {
      setBuyer(null);
      setSupplier(null);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    setBuyer(null);
    setSupplier(null);

    if (target.type === "buyer") {
      apiClient
        .getBuyerProfile(target.id)
        .then((res) => {
          if (active) setBuyer(res);
        })
        .catch((err: unknown) => {
          if (active) {
            setError(
              err instanceof Error
                ? err.message
                : "Error cargando Perfil 360° de Entidad Compradora"
            );
          }
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    } else {
      apiClient
        .getSupplierProfile(target.id)
        .then((res) => {
          if (active) setSupplier(res);
        })
        .catch((err: unknown) => {
          if (active) {
            setError(
              err instanceof Error
                ? err.message
                : "Error cargando Perfil 360° de Proveedor"
            );
          }
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }

    return () => {
      active = false;
    };
  }, [target]);

  useEffect(() => {
    if (!target) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [target, onClose]);

  if (!target) return null;

  const maxMonthlyVal =
    buyer?.monthly_spend.reduce((acc, m) => {
      const v = decimalToCentavos(m.total_value_cop);
      return v > acc ? v : acc;
    }, 0n) ?? 0n;

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={
        target.type === "buyer"
          ? "Perfil 360° de Entidad Compradora"
          : "Perfil 360° de Proveedor"
      }
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="drawer-panel">
        <div className="drawer-header">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span className="badge badge-teal">
                {target.type === "buyer"
                  ? "PERFIL 360° ENTIDAD COMPRADORA"
                  : "PERFIL 360° PROVEEDOR / UT"}
              </span>
              {supplier && <SeverityBadge severity={supplier.risk_tier} />}
              {supplier?.tiene_sancion_paco && (
                <span className="badge badge-critical">SANCIÓN PACO VIGENTE</span>
              )}
              {supplier && (
                <span className={`badge ${supplier.dv_valido ? "badge-ok" : "badge-high"}`}>
                  {supplier.dv_valido ? "DIAN DV OK" : "DV Revisar"}
                </span>
              )}
            </div>
            <h2 style={{ fontSize: 16, fontWeight: 700, marginTop: 6 }}>
              {buyer?.nombre_entidad ?? supplier?.canonical_name ?? target.id}
            </h2>
            <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 2 }}>
              {buyer
                ? `NIT ${buyer.nit_entidad_norm} · ${buyer.municipio}, ${buyer.departamento} · DIVIPOLA ${buyer.codigo_divipola}`
                : supplier
                  ? `ID ${supplier.entity_id} · NIT ${supplier.nit_canonical} · ${entityTypeLabel(supplier.entity_type)}`
                  : `Identificador: ${target.id}`}
            </div>
          </div>

          <button
            type="button"
            className="btn"
            onClick={onClose}
            id="close-profile-drawer-btn"
          >
            Cerrar
          </button>
        </div>

        <div className="drawer-body">
          {loading && <div className="state-banner">Consultando ficha 360° en capa Gold...</div>}
          {error && <div className="alert-banner">{error}</div>}

          {/* BUYER 360 PROFILE */}
          {!loading && buyer && (
            <>
              <section className="detail-section">
                <div className="section-label">Indicadores Financieros y Contratación Directa</div>
                <div className="finance-grid">
                  <div className="kv-item">
                    <span className="kv-key">Total Contratado</span>
                    <span className="kv-val mono" style={{ color: "var(--accent-teal)", fontWeight: 700 }}>
                      {formatCompactCop(buyer.valor_total_cop)}
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-tertiary)" }}>
                      {formatExactCop(buyer.valor_total_cop)}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Adiciones Acumuladas</span>
                    <span className="kv-val mono">{formatExactCop(buyer.valor_adiciones_cop)}</span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Contratos / % Directa</span>
                    <span className="kv-val mono">
                      {buyer.total_contratos} · {buyer.pct_contratacion_directa}%
                    </span>
                  </div>
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">Índice de Buena Contratación (Opentender)</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {[
                    { label: "Buena Contratación Global", val: buyer.good_procurement_score, cls: "" },
                    { label: "Transparencia", val: buyer.transparency_score, cls: "slate" },
                    { label: "Integridad Ley 80/1150", val: buyer.integrity_score, cls: "" },
                  ].map((s) => (
                    <div key={s.label} className="score-bar-row">
                      <span style={{ width: 170, fontWeight: 500, color: "var(--ink-primary)" }}>
                        {s.label}
                      </span>
                      <div className="bar-track" style={{ flex: 1 }}>
                        <div
                          className={`bar-fill ${s.cls}`}
                          style={{ width: `${Math.max(2, scoreToPercent(s.val))}%` }}
                        />
                      </div>
                      <span className="mono" style={{ width: 52, textAlign: "right", fontWeight: 700 }}>
                        {s.val}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              {buyer.monthly_spend.length > 0 && (
                <section className="detail-section">
                  <div className="section-label">Serie Mensual de Gasto Contratado</div>
                  <div className="monthly-chart">
                    {buyer.monthly_spend.map((pt) => {
                      const pct = ratioPercent(decimalToCentavos(pt.total_value_cop), maxMonthlyVal);
                      return (
                        <div
                          key={pt.month}
                          className="monthly-bar-col"
                          title={`${pt.month}: ${formatExactCop(pt.total_value_cop)} (${pt.contracts} contr.)`}
                        >
                          <div className="monthly-bar-track">
                            <div
                              className="monthly-bar-fill"
                              style={{ height: `${Math.max(8, pct)}%` }}
                            />
                          </div>
                          <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-secondary)" }}>
                            {pt.month}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              <section className="detail-section">
                <div className="section-label">Mezcla por Modalidad ({buyer.by_modality.length})</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {buyer.by_modality.map((m) => (
                    <div
                      key={m.modalidad}
                      style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}
                    >
                      <span>
                        {m.modalidad}{" "}
                        <span className="mono" style={{ color: "var(--ink-tertiary)" }}>
                          ({m.contracts})
                        </span>
                      </span>
                      <span className="mono" style={{ fontWeight: 600 }}>
                        {formatExactCop(m.total_value_cop)}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">
                  Principales Proveedores Adjudicados ({buyer.top_suppliers.length})
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {buyer.top_suppliers.map((sup) => (
                    <div
                      key={sup.entity_id}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        padding: "7px 10px",
                        border: "1px solid var(--border-hairline)",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--bg-paper)",
                      }}
                    >
                      <div>
                        <button
                          type="button"
                          className="link-id"
                          style={{ fontFamily: "var(--font-sans)", fontSize: 12.5 }}
                          onClick={() => onSwitchProfile({ type: "supplier", id: sup.entity_id })}
                        >
                          {sup.canonical_name}
                        </button>
                        <div className="mono" style={{ fontSize: 11, color: "var(--ink-tertiary)" }}>
                          {sup.entity_id} · {sup.contracts} contrato(s)
                        </div>
                      </div>
                      <span className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>
                        {formatCompactCop(sup.total_value_cop)}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">
                  Contratos Recientes ({buyer.recent_contracts.length}) · Alertas ({buyer.red_flags.length})
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {buyer.recent_contracts.map((c) => (
                    <div
                      key={c.id_contrato}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                        padding: "7px 10px",
                        border: "1px solid var(--border-hairline)",
                        borderRadius: "var(--radius-sm)",
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <button
                          type="button"
                          className="link-id"
                          onClick={() => {
                            onClose();
                            onOpenContract(c.id_contrato);
                          }}
                        >
                          {c.id_contrato}
                        </button>
                        <div className="cell-secondary">
                          {c.nombre_contratista} · {c.fecha_firma}
                        </div>
                      </div>
                      <div style={{ textAlign: "right", flexShrink: 0 }}>
                        <div className="mono" style={{ fontWeight: 600, fontSize: 12 }}>
                          {formatCompactCop(c.valor_total)}
                        </div>
                        <SeverityBadge severity={c.max_severity} count={c.flags_count} />
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}

          {/* SUPPLIER / CONSORTIUM 360 PROFILE */}
          {!loading && supplier && (
            <>
              {supplier.tiene_sancion_paco && (
                <div className="alert-banner" style={{ marginBottom: 0 }}>
                  <strong>Alerta PACO / SIRI:</strong> Esta entidad registra sanción o inhabilidad vigente en los cruces de integridad de la capa Gold.
                </div>
              )}

              <section className="detail-section">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                  <div className="section-label" style={{ marginBottom: 0 }}>
                    Resumen de Riesgo y Contratación Canónica
                  </div>
                  {onInspectInGraph && (
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ height: 26, fontSize: 12 }}
                      onClick={() => {
                        onClose();
                        onInspectInGraph(supplier.entity_id);
                      }}
                    >
                      Ver en Grafo Contractual →
                    </button>
                  )}
                </div>
                <div className="finance-grid">
                  <div className="kv-item">
                    <span className="kv-key">Valor Total Adjudicado</span>
                    <span className="kv-val mono" style={{ color: "var(--accent-teal)", fontWeight: 700 }}>
                      {formatCompactCop(supplier.valor_total_cop)}
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-tertiary)" }}>
                      {formatExactCop(supplier.valor_total_cop)}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Puntaje de Riesgo</span>
                    <span className="kv-val mono" style={{ fontWeight: 700 }}>
                      {supplier.risk_score} / 100
                    </span>
                    <span style={{ fontSize: 11, color: "var(--ink-tertiary)" }}>
                      {supplier.total_flags} alerta(s) Ley 80/1150
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Contratos Resueltos</span>
                    <span className="kv-val mono">{supplier.total_contratos}</span>
                  </div>
                </div>
              </section>

              {(supplier.aliases.length > 0 || supplier.raw_nits.length > 0) && (
                <section className="detail-section">
                  <div className="section-label">Identidad Resuelta (Alias y NITs Originales)</div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {supplier.aliases.map((al) => (
                      <span key={al} className="badge badge-slate">
                        {al}
                      </span>
                    ))}
                    {supplier.raw_nits.map((rn) => (
                      <span key={rn} className="badge badge-low mono">
                        NIT raw: {rn}
                      </span>
                    ))}
                  </div>
                </section>
              )}

              {supplier.consortia_memberships.length > 0 && (
                <section className="detail-section">
                  <div className="section-label">
                    Participaciones en Consorcios / Uniones Temporales ({supplier.consortia_memberships.length})
                  </div>
                  <div className="table-wrap" style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)" }}>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Consorcio / Miembro</th>
                          <th className="right">%</th>
                          <th className="right">Valor COP</th>
                        </tr>
                      </thead>
                      <tbody>
                        {supplier.consortia_memberships.map((m, idx) => (
                          <tr key={`${m.id_contrato}-${m.member_entity_id}-${idx}`}>
                            <td>
                              <div className="cell-primary" style={{ fontSize: 12.5 }}>
                                {m.consortium_name}
                              </div>
                              <div className="cell-secondary">
                                Socio: {m.member_name} ·{" "}
                                <button
                                  type="button"
                                  className="link-id"
                                  style={{ fontSize: 11 }}
                                  onClick={() => {
                                    onClose();
                                    onOpenContract(m.id_contrato);
                                  }}
                                >
                                  {m.id_contrato}
                                </button>
                              </div>
                            </td>
                            <td className="right mono">{m.porcentaje_participacion}%</td>
                            <td className="right mono">{formatCompactCop(m.valor_participacion_cop)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              <section className="detail-section">
                <div className="section-label">
                  Principales Entidades Compradoras ({supplier.top_buyers.length})
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {supplier.top_buyers.map((b) => (
                    <div
                      key={b.nit_entidad_norm}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        padding: "7px 10px",
                        border: "1px solid var(--border-hairline)",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--bg-paper)",
                      }}
                    >
                      <div>
                        <button
                          type="button"
                          className="link-id"
                          style={{ fontFamily: "var(--font-sans)", fontSize: 12.5 }}
                          onClick={() => onSwitchProfile({ type: "buyer", id: b.nit_entidad_norm })}
                        >
                          {b.nombre_entidad}
                        </button>
                        <div className="mono" style={{ fontSize: 11, color: "var(--ink-tertiary)" }}>
                          NIT {b.nit_entidad_norm} · {b.departamento} · {b.contracts} contr.
                        </div>
                      </div>
                      <span className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>
                        {formatCompactCop(b.total_value_cop)}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">
                  Contratos Asociados ({supplier.contracts.length}) · Alertas ({supplier.red_flags.length})
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {supplier.contracts.map((c) => (
                    <div
                      key={c.id_contrato}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                        padding: "7px 10px",
                        border: "1px solid var(--border-hairline)",
                        borderRadius: "var(--radius-sm)",
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <button
                          type="button"
                          className="link-id"
                          onClick={() => {
                            onClose();
                            onOpenContract(c.id_contrato);
                          }}
                        >
                          {c.id_contrato}
                        </button>
                        <div className="cell-secondary">
                          {c.nombre_entidad} · {c.fecha_firma}
                        </div>
                      </div>
                      <div style={{ textAlign: "right", flexShrink: 0 }}>
                        <div className="mono" style={{ fontWeight: 600, fontSize: 12 }}>
                          {formatCompactCop(c.valor_total)}
                        </div>
                        <SeverityBadge severity={c.max_severity} count={c.flags_count} />
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
