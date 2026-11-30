import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { ProfileTarget, RedFlagListResponse, RiskTier } from "../types/api";
import { formatExactCop, shortHash } from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface RedFlagsViewProps {
  departments: string[];
  initialSeverity?: RiskTier | "";
  onOpenContract: (idContrato: string) => void;
  onOpenProfile?: (target: ProfileTarget) => void;
}

const RULE_FILTERS = [
  { id: "", label: "Todas las reglas" },
  { id: "RF-001", label: "RF-001 Adiciones > 50%" },
  { id: "RF-002", label: "RF-002 Fraccionamiento" },
  { id: "RF-003", label: "RF-003 Único Oferente / Plazo" },
  { id: "RF-004", label: "RF-004 Sanción PACO" },
  { id: "RF-005", label: "RF-005 Atipicidad / Concentración" },
];

export function RedFlagsView({
  departments,
  initialSeverity = "",
  onOpenContract,
  onOpenProfile,
}: RedFlagsViewProps) {
  const [ruleId, setRuleId] = useState("");
  const [severity, setSeverity] = useState<RiskTier | "">(initialSeverity);
  const [departamento, setDepartamento] = useState("");
  const [data, setData] = useState<RedFlagListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSeverity(initialSeverity);
  }, [initialSeverity]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);

    apiClient
      .listRedFlags({
        rule_id: ruleId || undefined,
        severity: severity || undefined,
        departamento: departamento || undefined,
        limit: 100,
        offset: 0,
      })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Error cargando alertas Red Flag");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [ruleId, severity, departamento]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Consola de Auditoría — Alertas Ley 80 / Ley 1150</h1>
          <p className="page-subtitle">
            Reglas forenses determinísticas ejecutadas en batch sobre la capa Gold con fundamento legal explícito y trazabilidad criptográfica <code className="mono">rule_sql_hash</code>.
          </p>
        </div>
        <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
          {data?.total ?? 0} alerta(s) registradas
        </div>
      </div>

      <div className="filter-bar" style={{ justifyContent: "space-between" }}>
        <div className="pill-row" role="group" aria-label="Filtro por regla Red Flag">
          {RULE_FILTERS.map((rf) => (
            <button
              key={rf.id || "all"}
              type="button"
              className={`pill-btn ${ruleId === rf.id ? "active" : ""}`}
              onClick={() => setRuleId(rf.id)}
            >
              {rf.label}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <select
            id="redflags-severity-select"
            className="select"
            value={severity}
            onChange={(e) => setSeverity(e.target.value as RiskTier | "")}
          >
            <option value="">Todas las severidades</option>
            <option value="CRITICAL">Crítica</option>
            <option value="HIGH">Alta</option>
            <option value="MEDIUM">Media</option>
            <option value="LOW">Baja</option>
          </select>

          <select
            id="redflags-dept-select"
            className="select"
            value={departamento}
            onChange={(e) => setDepartamento(e.target.value)}
          >
            <option value="">Todos los departamentos</option>
            {departments.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && <div className="alert-banner">{error}</div>}

      <section className="panel">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Regla / Severidad</th>
                <th>Contrato / Partes</th>
                <th className="right">Valor Total COP</th>
                <th className="right">Métrica vs. Umbral</th>
                <th>Fundamento Legal y Explicación</th>
                <th>Trazabilidad SQL</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={6} className="state-banner">
                    Cargando alertas Ley 80/1150...
                  </td>
                </tr>
              )}
              {!loading && data?.items.length === 0 && (
                <tr>
                  <td colSpan={6} className="state-banner">
                    No existen alertas para los filtros seleccionados.
                  </td>
                </tr>
              )}
              {!loading &&
                data?.items.map((flag) => (
                  <tr
                    key={flag.flag_id}
                    className="clickable"
                    onClick={() => onOpenContract(flag.id_contrato)}
                  >
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <span className="mono" style={{ fontWeight: 700 }}>
                          {flag.rule_id}
                        </span>
                        <SeverityBadge severity={flag.severity} />
                      </div>
                      <div className="cell-secondary">{flag.rule_name}</div>
                      <div className="cell-secondary mono">+{flag.risk_points} pts riesgo</div>
                    </td>

                    <td>
                      <button
                        type="button"
                        className="link-id"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenContract(flag.id_contrato);
                        }}
                      >
                        {flag.id_contrato}
                      </button>
                      <div className="cell-primary" style={{ fontSize: 12.5, marginTop: 2 }}>
                        {flag.nombre_entidad || "—"}
                      </div>
                      <div className="cell-secondary">
                        {onOpenProfile && flag.entity_id_contratista ? (
                          <button
                            type="button"
                            className="link-id"
                            style={{ fontFamily: "var(--font-sans)", fontSize: 11.5 }}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenProfile({
                                type: "supplier",
                                id: flag.entity_id_contratista ?? "",
                              });
                            }}
                          >
                            {flag.nombre_contratista || flag.entity_id_contratista}
                          </button>
                        ) : (
                          flag.nombre_contratista || "—"
                        )}
                        {flag.departamento ? ` · ${flag.departamento}` : ""}
                      </div>
                    </td>

                    <td className="right mono" style={{ fontWeight: 600 }}>
                      {formatExactCop(flag.valor_total)}
                    </td>

                    <td className="right mono">
                      <div style={{ fontWeight: 700, color: "var(--sev-critical)" }}>
                        {flag.metric_value}
                      </div>
                      <div className="cell-secondary">umbral {flag.threshold_value}</div>
                    </td>

                    <td style={{ maxWidth: 380 }}>
                      <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--accent-slate)" }}>
                        {flag.legal_basis}
                      </div>
                      <div style={{ fontSize: 12.5, marginTop: 3 }}>{flag.explanation}</div>
                    </td>

                    <td>
                      <div className="mono" style={{ fontSize: 11.5 }} title={flag.rule_sql_hash}>
                        SQL: {shortHash(flag.rule_sql_hash)}
                      </div>
                      <div
                        className="cell-secondary mono"
                        title={flag.lineage_hash}
                      >
                        Linaje: {shortHash(flag.lineage_hash)}
                      </div>
                      <div className="cell-secondary mono">{flag.dataset_version}</div>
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
