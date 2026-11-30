import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { ContractDetail, OcdsReleasePackage, ProfileTarget } from "../types/api";
import { formatCompactCop, formatExactCop, shortHash } from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface ContractDrawerProps {
  contractId: string | null;
  onClose: () => void;
  onInspectEntity?: (entityId: string) => void;
  onOpenProfile?: (target: ProfileTarget) => void;
}

export function ContractDrawer({
  contractId,
  onClose,
  onInspectEntity,
  onOpenProfile,
}: ContractDrawerProps) {
  const [detail, setDetail] = useState<ContractDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedHash, setCopiedHash] = useState(false);
  const [ocdsPkg, setOcdsPkg] = useState<OcdsReleasePackage | null>(null);
  const [ocdsOpen, setOcdsOpen] = useState(false);
  const [ocdsLoading, setOcdsLoading] = useState(false);

  useEffect(() => {
    if (!contractId) {
      setDetail(null);
      setOcdsPkg(null);
      setOcdsOpen(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    setCopiedHash(false);
    setOcdsPkg(null);
    setOcdsOpen(false);

    apiClient
      .getContractDetail(contractId)
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Error al cargar detalle del contrato");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [contractId]);

  useEffect(() => {
    if (!contractId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [contractId, onClose]);

  if (!contractId) return null;

  const copyLineageHash = () => {
    if (!detail?.lineage_hash) return;
    void navigator.clipboard?.writeText(detail.lineage_hash);
    setCopiedHash(true);
    window.setTimeout(() => setCopiedHash(false), 1800);
  };

  const toggleOcdsInspector = async () => {
    if (!detail) return;
    if (ocdsOpen) {
      setOcdsOpen(false);
      return;
    }
    setOcdsOpen(true);
    if (!ocdsPkg) {
      setOcdsLoading(true);
      try {
        const pkg = await apiClient.getContractOcds(detail.id_contrato);
        setOcdsPkg(pkg);
      } catch {
        // handled silently via fallback message
      } finally {
        setOcdsLoading(false);
      }
    }
  };

  const downloadOcdsJson = () => {
    if (!detail) return;
    if (ocdsPkg) {
      const blob = new Blob([JSON.stringify(ocdsPkg, null, 2)], {
        type: "application/json;charset=utf-8",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${detail.id_contrato}.ocds.json`;
      a.click();
      URL.revokeObjectURL(url);
    } else {
      window.open(apiClient.getContractOcdsUrl(detail.id_contrato), "_blank", "noreferrer");
    }
  };

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Detalle forense del contrato"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="drawer-panel">
        <div className="drawer-header">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span className="mono" style={{ fontWeight: 700, fontSize: 15, color: "var(--accent-teal)" }}>
                {contractId}
              </span>
              {detail && (
                <SeverityBadge severity={detail.max_severity} count={detail.flags_count} />
              )}
              {detail?.es_consorcio_ut && (
                <span className="badge badge-teal">Consorcio / UT</span>
              )}
              {detail?.tiene_sancion_paco && (
                <span className="badge badge-critical">Sanción PACO Vigente</span>
              )}
            </div>
            {detail && (
              <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-tertiary)", marginTop: 4 }}>
                OCID: {detail.ocid} · Proceso: {detail.id_proceso} · Fuente: {detail.source_dataset.toUpperCase()}
              </div>
            )}
          </div>
          <button
            type="button"
            className="btn"
            onClick={onClose}
            id="close-contract-drawer-btn"
          >
            Cerrar
          </button>
        </div>

        <div className="drawer-body">
          {loading && <div className="state-banner">Consultando expediente Gold en DuckDB...</div>}
          {error && <div className="alert-banner">{error}</div>}

          {!loading && detail && (
            <>
              {/* 5-Stage TED / OCDS 1.1 Lifecycle Timeline */}
              <section className="detail-section">
                <div className="section-label">Ciclo Contractual de 5 Etapas (TED / OCDS 1.1)</div>
                <div className="ocds-timeline">
                  {[
                    {
                      stage: "1. Planeación",
                      sub: formatCompactCop(detail.presupuesto_oficial),
                      meta: "Presupuesto oficial",
                      active: true,
                    },
                    {
                      stage: "2. Licitación",
                      sub: detail.fecha_publicacion || "—",
                      meta: `${detail.numero_oferentes} ofer. · ${detail.dias_publicacion}d`,
                      active: true,
                    },
                    {
                      stage: "3. Adjudicación",
                      sub: formatCompactCop(detail.valor_contrato),
                      meta: detail.fecha_firma || "—",
                      active: true,
                    },
                    {
                      stage: "4. Contrato",
                      sub: formatCompactCop(detail.valor_total),
                      meta:
                        detail.valor_adiciones !== "0.00"
                          ? `+${detail.ratio_adiciones_pct}% adic.`
                          : "Sin adiciones",
                      active: true,
                    },
                    {
                      stage: "5. Ejecución",
                      sub: formatCompactCop(detail.valor_pagado),
                      meta: detail.estado_contrato,
                      active: detail.valor_pagado !== "0.00",
                    },
                  ].map((step) => (
                    <div
                      key={step.stage}
                      className={`ocds-step ${step.active ? "active" : ""}`}
                    >
                      <div className="ocds-step-title">{step.stage}</div>
                      <div className="ocds-step-val mono">{step.sub}</div>
                      <div className="ocds-step-meta">{step.meta}</div>
                    </div>
                  ))}
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">Objeto y Partes Contratantes</div>
                <p style={{ fontSize: 13.5, lineHeight: 1.55, marginBottom: 14 }}>
                  {detail.objeto_contrato}
                </p>
                <div className="kv-grid">
                  <div className="kv-item">
                    <span className="kv-key">Entidad Estatal</span>
                    {onOpenProfile ? (
                      <button
                        type="button"
                        className="link-id"
                        style={{ fontFamily: "var(--font-sans)", fontSize: 13 }}
                        onClick={() => {
                          onClose();
                          onOpenProfile({ type: "buyer", id: detail.nit_entidad_norm });
                        }}
                      >
                        {detail.nombre_entidad} ↗
                      </button>
                    ) : (
                      <span className="kv-val">{detail.nombre_entidad}</span>
                    )}
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                      NIT {detail.nit_entidad_norm} · DIVIPOLA {detail.codigo_divipola}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Contratista Adjudicatario</span>
                    {onOpenProfile ? (
                      <button
                        type="button"
                        className="link-id"
                        style={{ fontFamily: "var(--font-sans)", fontSize: 13 }}
                        onClick={() => {
                          onClose();
                          onOpenProfile({ type: "supplier", id: detail.nit_contratista_norm });
                        }}
                      >
                        {detail.nombre_contratista} ↗
                      </button>
                    ) : (
                      <span className="kv-val">{detail.nombre_contratista}</span>
                    )}
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                      NIT {detail.nit_contratista_norm}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Ubicación Territorial</span>
                    <span className="kv-val">
                      {detail.municipio}, {detail.departamento}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Clasificación UNSPSC</span>
                    <span className="kv-val">
                      <span className="mono">{detail.codigo_unspsc}</span>
                      {detail.descripcion_unspsc ? ` — ${detail.descripcion_unspsc}` : ""}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Modalidad y Estado</span>
                    <span className="kv-val">
                      {detail.modalidad_contratacion} · {detail.estado_contrato}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Competencia y Plazos</span>
                    <span className="kv-val mono">
                      {detail.numero_oferentes} oferente(s) · {detail.dias_publicacion} días publicación
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Publicación / Firma</span>
                    <span className="kv-val mono">
                      {detail.fecha_publicacion} → {detail.fecha_firma}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Ejecución (Inicio / Fin)</span>
                    <span className="kv-val mono">
                      {detail.fecha_inicio} → {detail.fecha_fin}
                    </span>
                  </div>
                </div>
              </section>

              <section className="detail-section">
                <div className="section-label">Cifras Financieras Exactas — DECIMAL(18,2) COP</div>
                <div className="finance-grid">
                  <div className="kv-item">
                    <span className="kv-key">Valor Inicial</span>
                    <span className="kv-val mono">{formatExactCop(detail.valor_contrato)}</span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Valor Adiciones</span>
                    <span
                      className="kv-val mono"
                      style={{
                        color:
                          detail.valor_adiciones !== "0.00" ? "var(--sev-high)" : "var(--ink-primary)",
                      }}
                    >
                      {formatExactCop(detail.valor_adiciones)}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Valor Total</span>
                    <span className="kv-val mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                      {formatExactCop(detail.valor_total)}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Valor Pagado</span>
                    <span className="kv-val mono">{formatExactCop(detail.valor_pagado)}</span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Presupuesto Oficial</span>
                    <span className="kv-val mono">{formatExactCop(detail.presupuesto_oficial)}</span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-key">Ratio Adiciones</span>
                    <span className="kv-val mono">{detail.ratio_adiciones_pct}%</span>
                  </div>
                </div>
              </section>

              {detail.ut_members.length > 0 && (
                <section className="detail-section">
                  <div className="section-label">
                    Integrantes Desagregados del Consorcio / Unión Temporal ({detail.ut_members.length})
                  </div>
                  <div className="table-wrap" style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)" }}>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Miembro</th>
                          <th>NIT Canónico</th>
                          <th className="right">Participación</th>
                          <th className="right">Valor Asignado COP</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.ut_members.map((m) => (
                          <tr key={m.member_entity_id}>
                            <td>
                              {onInspectEntity ? (
                                <button
                                  type="button"
                                  className="link-id"
                                  style={{ fontFamily: "var(--font-sans)", fontSize: 12.5 }}
                                  onClick={() => {
                                    onClose();
                                    onInspectEntity(m.member_entity_id);
                                  }}
                                >
                                  {m.member_name}
                                </button>
                              ) : (
                                <span className="cell-primary">{m.member_name}</span>
                              )}
                            </td>
                            <td className="mono">{m.member_nit_canonical}</td>
                            <td className="right mono">{m.porcentaje_participacion}%</td>
                            <td className="right mono">{formatExactCop(m.valor_participacion_cop)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              <section className="detail-section">
                <div className="section-label">
                  Alertas de Integridad Ley 80/1150 ({detail.red_flags.length})
                </div>
                {detail.red_flags.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
                    No se activaron reglas Red Flag en este contrato para el corte activo.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {detail.red_flags.map((rf) => (
                      <div
                        key={rf.flag_id}
                        style={{
                          border: "1px solid var(--border-hairline)",
                          borderLeft:
                            rf.severity === "CRITICAL"
                              ? "3px solid var(--sev-critical)"
                              : "3px solid var(--sev-high)",
                          borderRadius: "var(--radius-sm)",
                          padding: "12px 14px",
                          backgroundColor: "var(--bg-paper)",
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <div>
                            <span className="mono" style={{ fontWeight: 700, marginRight: 8 }}>
                              {rf.rule_id}
                            </span>
                            <span style={{ fontWeight: 600 }}>{rf.rule_name}</span>
                          </div>
                          <SeverityBadge severity={rf.severity} />
                        </div>
                        <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 4 }}>
                          Base legal: {rf.legal_basis}
                        </div>
                        <p style={{ fontSize: 12.5, marginTop: 6 }}>{rf.explanation}</p>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 6 }}>
                          Métrica: {rf.metric_value} vs. Umbral: {rf.threshold_value} · Puntos riesgo: +{rf.risk_points} · SQL Hash: {shortHash(rf.rule_sql_hash)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="detail-section">
                <div className="section-label">Trazabilidad Criptográfica y Linaje del Corte</div>
                <div className="lineage-box">
                  <div>
                    <strong>Versión del corte:</strong>{" "}
                    <span className="mono">{detail.dataset_version}</span> ·{" "}
                    <strong>Fecha de corte:</strong>{" "}
                    <span className="mono">{detail.cutoff_date}</span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong>SHA-256 Lineage Hash:</strong>
                    <code className="hash-code">{detail.lineage_hash}</code>
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ height: 24, fontSize: 11.5 }}
                      onClick={copyLineageHash}
                    >
                      {copiedHash ? "Copiado" : "Copiar"}
                    </button>
                  </div>
                </div>
              </section>

              {/* OCDS 1.1 Release Package Inspector & Downloader */}
              <section className="detail-section">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div className="section-label" style={{ marginBottom: 0 }}>
                    Estándar Abierto OCDS 1.1 Release Package
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      type="button"
                      className="btn"
                      style={{ height: 28, fontSize: 12 }}
                      onClick={() => void toggleOcdsInspector()}
                    >
                      {ocdsOpen ? "Ocultar JSON OCDS 1.1" : "Inspeccionar JSON OCDS 1.1"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      style={{ height: 28, fontSize: 12 }}
                      onClick={downloadOcdsJson}
                    >
                      ↓ Descargar OCDS 1.1
                    </button>
                  </div>
                </div>
                {ocdsOpen && (
                  <div style={{ marginTop: 10 }}>
                    {ocdsLoading ? (
                      <div className="state-banner">Construyendo paquete OCDS 1.1...</div>
                    ) : ocdsPkg ? (
                      <pre className="code-block mono">
                        {JSON.stringify(ocdsPkg, null, 2)}
                      </pre>
                    ) : (
                      <div className="panel-meta">
                        No fue posible cargar la vista previa OCDS 1.1.
                      </div>
                    )}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
