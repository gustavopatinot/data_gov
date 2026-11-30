import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { ContractListResponse, ProfileTarget, RiskTier } from "../types/api";
import { formatExactCop, shortHash } from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface ContractsViewProps {
  departments: string[];
  modalities: string[];
  initialDepartamento?: string;
  onOpenContract: (idContrato: string) => void;
  onOpenProfile?: (target: ProfileTarget) => void;
}

const PAGE_SIZE = 20;

export function ContractsView({
  departments,
  modalities,
  initialDepartamento = "",
  onOpenContract,
  onOpenProfile,
}: ContractsViewProps) {
  const [departamento, setDepartamento] = useState(initialDepartamento);
  const [modalidad, setModalidad] = useState("");
  const [riskTier, setRiskTier] = useState<RiskTier | "">("");
  const [queryText, setQueryText] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [offset, setOffset] = useState(0);

  const [data, setData] = useState<ContractListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDepartamento(initialDepartamento);
    setOffset(0);
  }, [initialDepartamento]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);

    apiClient
      .listContracts({
        departamento: departamento || undefined,
        modalidad: modalidad || undefined,
        risk_tier: riskTier || undefined,
        q: appliedQuery || undefined,
        limit: PAGE_SIZE,
        offset,
      })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Error cargando contratos Gold");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [departamento, modalidad, riskTier, appliedQuery, offset]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setOffset(0);
    setAppliedQuery(queryText.trim());
  };

  const resetFilters = () => {
    setDepartamento("");
    setModalidad("");
    setRiskTier("");
    setQueryText("");
    setAppliedQuery("");
    setOffset(0);
  };

  const total = data?.total ?? 0;
  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(offset + PAGE_SIZE, total);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Explorador de Contratos y Centro de Descargas OCDS 1.1</h1>
          <p className="page-subtitle">
            Consulta directa sobre <code className="mono">gold_contracts</code> con preservación de ceros a la izquierda (DIVIPOLA/UNSPSC), perfiles 360° y exportación trazable.
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)", marginRight: 4 }}>
            {total.toLocaleString("es-CO")} contrato(s)
          </span>
          <a
            id="download-contracts-csv-btn"
            className="btn"
            href={apiClient.getExportContractsUrl({
              format: "csv",
              departamento: departamento || undefined,
              modalidad: modalidad || undefined,
              risk_tier: riskTier || undefined,
            })}
            download
          >
            ↓ CSV
          </a>
          <a
            id="download-contracts-json-btn"
            className="btn"
            href={apiClient.getExportContractsUrl({
              format: "json",
              departamento: departamento || undefined,
              modalidad: modalidad || undefined,
              risk_tier: riskTier || undefined,
            })}
            download
          >
            ↓ JSON
          </a>
          <a
            id="download-contracts-ocds-btn"
            className="btn btn-primary"
            href={apiClient.getOcdsPackageUrl({
              departamento: departamento || undefined,
              modalidad: modalidad || undefined,
              limit: 50,
            })}
            target="_blank"
            rel="noreferrer"
          >
            ↓ OCDS 1.1
          </a>
        </div>
      </div>

      <form className="filter-bar" onSubmit={handleSearchSubmit}>
        <input
          id="contracts-search-input"
          className="input input-grow"
          type="search"
          placeholder="Buscar por ID contrato, objeto, entidad, contratista o NIT..."
          value={queryText}
          onChange={(e) => setQueryText(e.target.value)}
        />
        <select
          id="contracts-dept-select"
          className="select"
          value={departamento}
          onChange={(e) => {
            setDepartamento(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">Todos los departamentos</option>
          {departments.map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>

        <select
          id="contracts-modality-select"
          className="select"
          value={modalidad}
          onChange={(e) => {
            setModalidad(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">Todas las modalidades</option>
          {modalities.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>

        <select
          id="contracts-severity-select"
          className="select"
          value={riskTier}
          onChange={(e) => {
            setRiskTier(e.target.value as RiskTier | "");
            setOffset(0);
          }}
        >
          <option value="">Todas las severidades</option>
          <option value="CRITICAL">Crítica</option>
          <option value="HIGH">Alta</option>
          <option value="MEDIUM">Media</option>
          <option value="LOW">Baja / Sin alerta</option>
        </select>

        <button type="submit" className="btn btn-primary" id="contracts-filter-btn">
          Aplicar
        </button>
        <button type="button" className="btn" onClick={resetFilters}>
          Limpiar
        </button>
      </form>

      {error && <div className="alert-banner">{error}</div>}

      <section className="panel">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>ID Contrato / Linaje</th>
                <th>Entidad Estatal</th>
                <th>Contratista</th>
                <th>Modalidad / UNSPSC</th>
                <th className="right">Valor Total COP</th>
                <th className="right">Adiciones COP</th>
                <th>Riesgo</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={7} className="state-banner">
                    Consultando capa Gold...
                  </td>
                </tr>
              )}
              {!loading && data && data.items.length === 0 && (
                <tr>
                  <td colSpan={7} className="state-banner">
                    No hay contratos que coincidan con los criterios actuales.
                  </td>
                </tr>
              )}
              {!loading &&
                data?.items.map((c) => (
                  <tr
                    key={c.id_contrato}
                    className="clickable"
                    onClick={() => onOpenContract(c.id_contrato)}
                  >
                    <td>
                      <button
                        type="button"
                        className="link-id"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenContract(c.id_contrato);
                        }}
                      >
                        {c.id_contrato}
                      </button>
                      <div className="cell-secondary mono">
                        {c.fecha_firma} · {c.source_dataset.toUpperCase()} · {shortHash(c.lineage_hash)}
                      </div>
                    </td>
                    <td>
                      {onOpenProfile ? (
                        <button
                          type="button"
                          className="link-id"
                          style={{ fontFamily: "var(--font-sans)", fontSize: 13 }}
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenProfile({ type: "buyer", id: c.nit_entidad_norm });
                          }}
                        >
                          {c.nombre_entidad}
                        </button>
                      ) : (
                        <div className="cell-primary">{c.nombre_entidad}</div>
                      )}
                      <div className="cell-secondary mono">
                        {c.municipio}, {c.departamento} · DIVIPOLA {c.codigo_divipola}
                      </div>
                    </td>
                    <td>
                      <div className="cell-primary" style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        {onOpenProfile ? (
                          <button
                            type="button"
                            className="link-id"
                            style={{ fontFamily: "var(--font-sans)", fontSize: 13 }}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenProfile({ type: "supplier", id: c.nit_contratista_norm });
                            }}
                          >
                            {c.nombre_contratista}
                          </button>
                        ) : (
                          <span>{c.nombre_contratista}</span>
                        )}
                        {c.es_consorcio_ut && <span className="badge badge-teal">UT</span>}
                      </div>
                      <div className="cell-secondary mono">NIT {c.nit_contratista_norm}</div>
                    </td>
                    <td>
                      <div>{c.modalidad_contratacion}</div>
                      <div className="cell-secondary mono">UNSPSC {c.codigo_unspsc}</div>
                    </td>
                    <td className="right mono" style={{ fontWeight: 600 }}>
                      {formatExactCop(c.valor_total)}
                    </td>
                    <td
                      className="right mono"
                      style={{
                        color: c.valor_adiciones !== "0.00" ? "var(--sev-high)" : "var(--ink-tertiary)",
                      }}
                    >
                      {formatExactCop(c.valor_adiciones)}
                    </td>
                    <td>
                      <SeverityBadge severity={c.max_severity} count={c.flags_count} />
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>

        <div className="pagination">
          <span className="mono">
            Mostrando {pageStart}–{pageEnd} de {total}
          </span>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn"
              disabled={offset === 0 || loading}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              Anterior
            </button>
            <button
              type="button"
              className="btn"
              disabled={offset + PAGE_SIZE >= total || loading}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Siguiente
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
