import { useEffect, useMemo, useState } from "react";
import { apiClient } from "../api/client";
import type {
  EntityGraphResponse,
  EntityListResponse,
  EntityType,
  GraphEdge,
  GraphNode,
  ResolvedEntityItem,
  RiskTier,
} from "../types/api";
import {
  entityTypeLabel,
  formatCompactCop,
  formatExactCop,
} from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface EntitiesGraphViewProps {
  initialEntityId?: string | null;
  onOpenContract: (idContrato: string) => void;
}

interface PositionedNode extends GraphNode {
  x: number;
  y: number;
}

function computeDeterministicLayout(
  graph: EntityGraphResponse
): PositionedNode[] {
  const width = 820;
  const height = 460;
  const buyers = graph.nodes.filter((n) => n.node_type === "BUYER");
  const consortiums = graph.nodes.filter((n) => n.node_type === "CONSORTIUM_UT");
  const suppliers = graph.nodes.filter(
    (n) => n.node_type !== "BUYER" && n.node_type !== "CONSORTIUM_UT"
  );

  // If all 3 tiers exist, lay out Left (BUYER) -> Center (CONSORTIUM_UT) -> Right (SUPPLIER)
  const columns: { nodes: GraphNode[]; x: number }[] = [];
  if (buyers.length > 0 && consortiums.length > 0 && suppliers.length > 0) {
    columns.push(
      { nodes: buyers, x: 145 },
      { nodes: consortiums, x: 410 },
      { nodes: suppliers, x: 675 }
    );
  } else {
    // Radial layout around center_entity_id
    const center = graph.nodes.find((n) => n.id === graph.center_entity_id);
    const others = graph.nodes.filter((n) => n.id !== graph.center_entity_id);
    const positioned: PositionedNode[] = [];
    if (center) {
      positioned.push({ ...center, x: width / 2, y: height / 2 });
    }
    const radiusX = 270;
    const radiusY = 165;
    others.forEach((node, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, others.length) - Math.PI / 2;
      positioned.push({
        ...node,
        x: Math.round(width / 2 + radiusX * Math.cos(angle)),
        y: Math.round(height / 2 + radiusY * Math.sin(angle)),
      });
    });
    return positioned;
  }

  const positioned: PositionedNode[] = [];
  for (const col of columns) {
    const count = col.nodes.length;
    const step = (height - 100) / Math.max(1, count);
    col.nodes.forEach((node, idx) => {
      const y = count === 1 ? height / 2 : Math.round(55 + step * idx + step / 2);
      positioned.push({ ...node, x: col.x, y });
    });
  }
  return positioned;
}

function truncateLabel(label: string, maxLen = 24): string {
  return label.length > maxLen ? `${label.slice(0, maxLen - 1)}…` : label;
}

export function EntitiesGraphView({
  initialEntityId = null,
  onOpenContract,
}: EntitiesGraphViewProps) {
  const [entityType, setEntityType] = useState<EntityType | "">("");
  const [riskTier, setRiskTier] = useState<RiskTier | "">("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedQ, setAppliedQ] = useState("");

  const [entities, setEntities] = useState<EntityListResponse | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [selectedEntityId, setSelectedEntityId] = useState<string | null>(initialEntityId);
  const [graph, setGraph] = useState<EntityGraphResponse | null>(null);
  const [loadingGraph, setLoadingGraph] = useState(false);
  const [graphError, setGraphError] = useState<string | null>(null);

  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [inspectedNode, setInspectedNode] = useState<GraphNode | null>(null);
  const [inspectedEdge, setInspectedEdge] = useState<GraphEdge | null>(null);

  useEffect(() => {
    if (initialEntityId) {
      setSelectedEntityId(initialEntityId);
    }
  }, [initialEntityId]);

  useEffect(() => {
    let active = true;
    setLoadingList(true);
    setListError(null);

    apiClient
      .listEntities({
        entity_type: entityType || undefined,
        risk_tier: riskTier || undefined,
        q: appliedQ || undefined,
        limit: 50,
        offset: 0,
      })
      .then((res) => {
        if (!active) return;
        setEntities(res);
        if (!selectedEntityId && res.items.length > 0) {
          const preferred =
            res.items.find((e) => e.entity_type === "CONSORTIUM_UT") ?? res.items[0];
          setSelectedEntityId(preferred.entity_id);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setListError(err instanceof Error ? err.message : "Error cargando entidades resueltas");
        }
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });

    return () => {
      active = false;
    };
  }, [entityType, riskTier, appliedQ]);

  useEffect(() => {
    if (!selectedEntityId) {
      setGraph(null);
      return;
    }
    let active = true;
    setLoadingGraph(true);
    setGraphError(null);
    setInspectedEdge(null);

    apiClient
      .getEntityGraph(selectedEntityId)
      .then((res) => {
        if (!active) return;
        setGraph(res);
        const center = res.nodes.find((n) => n.id === res.center_entity_id) ?? null;
        setInspectedNode(center);
      })
      .catch((err: unknown) => {
        if (active) {
          setGraphError(err instanceof Error ? err.message : "Error cargando subgrafo");
          setGraph(null);
        }
      })
      .finally(() => {
        if (active) setLoadingGraph(false);
      });

    return () => {
      active = false;
    };
  }, [selectedEntityId]);

  const positionedNodes = useMemo(
    () => (graph ? computeDeterministicLayout(graph) : []),
    [graph]
  );

  const nodeMap = useMemo(() => {
    const map = new Map<string, PositionedNode>();
    for (const n of positionedNodes) map.set(n.id, n);
    return map;
  }, [positionedNodes]);

  const selectedEntityRecord: ResolvedEntityItem | undefined = useMemo(
    () => entities?.items.find((e) => e.entity_id === selectedEntityId),
    [entities, selectedEntityId]
  );

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setAppliedQ(searchInput.trim());
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Grafo de Entidades, Consorcios y Uniones Temporales</h1>
          <p className="page-subtitle">
            Resolución canónica de entidades (validación DIAN DV, alias consolidados, sanciones PACO) y relaciones Entidad Estatal ↔ Consorcio/UT ↔ Miembros.
          </p>
        </div>
        <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
          {entities?.total ?? 0} entidades resueltas
        </div>
      </div>

      <form className="filter-bar" onSubmit={handleSearch}>
        <input
          id="entities-search-input"
          className="input input-grow"
          type="search"
          placeholder="Buscar por razón social, alias o NIT canónico..."
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
        />
        <select
          id="entities-type-select"
          className="select"
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as EntityType | "")}
        >
          <option value="">Todos los tipos</option>
          <option value="CONSORTIUM_UT">Consorcio / UT</option>
          <option value="SUPPLIER">Contratista</option>
          <option value="BUYER">Entidad Estatal</option>
        </select>
        <select
          id="entities-risk-select"
          className="select"
          value={riskTier}
          onChange={(e) => setRiskTier(e.target.value as RiskTier | "")}
        >
          <option value="">Todos los niveles</option>
          <option value="CRITICAL">Crítica</option>
          <option value="HIGH">Alta</option>
          <option value="MEDIUM">Media</option>
          <option value="LOW">Baja</option>
        </select>
        <button type="submit" className="btn btn-primary">
          Filtrar
        </button>
      </form>

      {listError && <div className="alert-banner">{listError}</div>}

      <div className="grid-entities">
        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Entidades Canónicas Resueltas</h2>
            <span className="panel-meta">Ordenadas por puntaje de riesgo</span>
          </div>
          <div className="entity-list-scroll">
            {loadingList && <div className="state-banner">Cargando entidades...</div>}
            {!loadingList && entities?.items.length === 0 && (
              <div className="state-banner">Sin entidades coincidentes.</div>
            )}
            {!loadingList &&
              entities?.items.map((ent) => {
                const isSelected = ent.entity_id === selectedEntityId;
                return (
                  <div
                    key={ent.entity_id}
                    className={`entity-row ${isSelected ? "selected" : ""}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => setSelectedEntityId(ent.entity_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedEntityId(ent.entity_id);
                      }
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                      <span className="cell-primary" style={{ fontSize: 13 }}>
                        {ent.canonical_name}
                      </span>
                      <SeverityBadge severity={ent.risk_tier} />
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                        NIT {ent.nit_canonical}
                      </span>
                      <span className={`badge ${ent.dv_valido ? "badge-ok" : "badge-high"}`}>
                        {ent.dv_valido ? "DIAN DV OK" : "DV Revisar"}
                      </span>
                      <span className="badge badge-slate">
                        {entityTypeLabel(ent.entity_type)}
                      </span>
                      {ent.tiene_sancion_paco && (
                        <span className="badge badge-critical">PACO</span>
                      )}
                    </div>
                    <div
                      className="mono"
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: 11.5,
                        color: "var(--ink-secondary)",
                      }}
                    >
                      <span>
                        Score {ent.risk_score} · {ent.total_flags} alerta(s) · {ent.aliases.length} alias
                      </span>
                      <span style={{ fontWeight: 600, color: "var(--ink-primary)" }}>
                        {formatCompactCop(ent.valor_total_cop)}
                      </span>
                    </div>
                  </div>
                );
              })}
          </div>
        </section>

        <section className="panel">
          <div className="panel-header">
            <div>
              <h2 className="panel-title">Subgrafo Relacional (Entidad ↔ Consorcio/UT ↔ Miembros)</h2>
              <div className="panel-meta mono">
                {graph
                  ? `Centro: ${graph.center_entity_id} · ${graph.nodes.length} nodos · ${graph.edges.length} aristas`
                  : "Seleccione una entidad en la columna izquierda"}
              </div>
            </div>
            {selectedEntityRecord && selectedEntityRecord.aliases.length > 0 && (
              <span className="panel-meta">
                Alias: {selectedEntityRecord.aliases.slice(0, 2).join(" / ")}
              </span>
            )}
          </div>

          <div className="graph-legend">
            <span className="legend-item">
              <span className="legend-swatch" style={{ backgroundColor: "#1E3A5F", borderRadius: 2 }} />
              Entidad Estatal (BUYER)
            </span>
            <span className="legend-item">
              <span
                className="legend-swatch"
                style={{ backgroundColor: "#0F4C5C", transform: "rotate(45deg)" }}
              />
              Consorcio / UT
            </span>
            <span className="legend-item">
              <span className="legend-swatch" style={{ backgroundColor: "#4B5563", borderRadius: 99 }} />
              Contratista (SUPPLIER)
            </span>
            <span className="legend-item">
              <span
                className="legend-swatch"
                style={{ border: "2px solid #B91C1C", borderRadius: 99, backgroundColor: "#FEF2F2" }}
              />
              Riesgo Crítico / Sanción PACO
            </span>
          </div>

          <div className="graph-canvas-wrap">
            {loadingGraph && <div className="state-banner">Construyendo subgrafo Gold...</div>}
            {graphError && <div className="alert-banner" style={{ margin: 16 }}>{graphError}</div>}
            {!loadingGraph && graph && (
              <svg
                className="graph-svg"
                viewBox="0 0 820 460"
                role="img"
                aria-label={`Subgrafo de relaciones de ${graph.center_entity_id}`}
              >
                <defs>
                  <marker
                    id="arrow-default"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#6B7280" />
                  </marker>
                  <marker
                    id="arrow-active"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F4C5C" />
                  </marker>
                </defs>

                {/* Edges */}
                {graph.edges.map((edge, idx) => {
                  const src = nodeMap.get(edge.source);
                  const tgt = nodeMap.get(edge.target);
                  if (!src || !tgt) return null;

                  const isHighlighted =
                    inspectedEdge?.edge_id === edge.edge_id ||
                    hoveredNodeId === edge.source ||
                    hoveredNodeId === edge.target;

                  const midX = (src.x + tgt.x) / 2;
                  const midY = (src.y + tgt.y) / 2 + (idx % 2 === 0 ? -18 : 18);
                  const pathD = `M ${src.x} ${src.y} Q ${midX} ${midY} ${tgt.x} ${tgt.y}`;

                  return (
                    <g
                      key={edge.edge_id}
                      style={{ cursor: "pointer" }}
                      onClick={() => {
                        setInspectedEdge(edge);
                        setInspectedNode(null);
                      }}
                    >
                      <path
                        d={pathD}
                        fill="none"
                        stroke={isHighlighted ? "#0F4C5C" : "#9CA3AF"}
                        strokeWidth={isHighlighted ? 2.4 : 1.5}
                        strokeDasharray={edge.relation_type === "MEMBER_OF" ? "5 3" : undefined}
                        markerEnd={isHighlighted ? "url(#arrow-active)" : "url(#arrow-default)"}
                      />
                      <rect
                        x={midX - 58}
                        y={midY - 12}
                        width={116}
                        height={20}
                        rx={3}
                        fill="#FFFFFF"
                        stroke={isHighlighted ? "#0F4C5C" : "#DFDCD2"}
                        strokeWidth={1}
                      />
                      <text
                        x={midX}
                        y={midY + 2}
                        textAnchor="middle"
                        fontSize="10"
                        fontFamily="IBM Plex Mono, monospace"
                        fill={isHighlighted ? "#0F4C5C" : "#374151"}
                        fontWeight={isHighlighted ? 600 : 500}
                      >
                        {formatCompactCop(edge.total_valor_cop)}
                      </text>
                    </g>
                  );
                })}

                {/* Nodes */}
                {positionedNodes.map((node) => {
                  const isCenter = node.id === graph.center_entity_id;
                  const isCritical = node.sanctioned || node.risk_tier === "CRITICAL";
                  const isActive =
                    inspectedNode?.id === node.id || hoveredNodeId === node.id;

                  const fillColor =
                    node.node_type === "BUYER"
                      ? "#1E3A5F"
                      : node.node_type === "CONSORTIUM_UT"
                        ? "#0F4C5C"
                        : isCritical
                          ? "#B91C1C"
                          : "#4B5563";

                  return (
                    <g
                      key={node.id}
                      transform={`translate(${node.x}, ${node.y})`}
                      style={{ cursor: "pointer" }}
                      onMouseEnter={() => setHoveredNodeId(node.id)}
                      onMouseLeave={() => setHoveredNodeId(null)}
                      onClick={() => {
                        setInspectedNode(node);
                        setInspectedEdge(null);
                      }}
                    >
                      {(isCenter || isActive || isCritical) && (
                        <circle
                          r={isCenter ? 28 : 24}
                          fill="none"
                          stroke={isCritical ? "#B91C1C" : "#0F4C5C"}
                          strokeWidth={isCenter ? 2.2 : 1.5}
                          strokeDasharray={isCenter ? undefined : "3 3"}
                        />
                      )}

                      {node.node_type === "BUYER" ? (
                        <rect
                          x={-17}
                          y={-17}
                          width={34}
                          height={34}
                          rx={5}
                          fill={fillColor}
                          stroke="#FFFFFF"
                          strokeWidth={2}
                        />
                      ) : node.node_type === "CONSORTIUM_UT" ? (
                        <polygon
                          points="0,-20 20,0 0,20 -20,0"
                          fill={fillColor}
                          stroke="#FFFFFF"
                          strokeWidth={2}
                        />
                      ) : (
                        <circle
                          r={17}
                          fill={fillColor}
                          stroke="#FFFFFF"
                          strokeWidth={2}
                        />
                      )}

                      <text
                        y={4}
                        textAnchor="middle"
                        fontSize="10"
                        fontWeight={700}
                        fontFamily="IBM Plex Mono, monospace"
                        fill="#FFFFFF"
                      >
                        {node.node_type === "BUYER"
                          ? "ENT"
                          : node.node_type === "CONSORTIUM_UT"
                            ? "UT"
                            : "PRO"}
                      </text>

                      <rect
                        x={-84}
                        y={25}
                        width={168}
                        height={20}
                        rx={3}
                        fill="rgba(255,255,255,0.94)"
                        stroke="#DFDCD2"
                        strokeWidth={0.8}
                      />
                      <text
                        y={39}
                        textAnchor="middle"
                        fontSize="10.5"
                        fontWeight={isCenter ? 700 : 500}
                        fontFamily="IBM Plex Sans, sans-serif"
                        fill="#111827"
                      >
                        {truncateLabel(node.label, 25)}
                      </text>
                    </g>
                  );
                })}
              </svg>
            )}
          </div>

          <div className="graph-inspector">
            {inspectedEdge ? (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <div>
                  <div className="section-label" style={{ marginBottom: 4 }}>
                    Arista Seleccionada · {inspectedEdge.relation_type}
                  </div>
                  <div style={{ fontSize: 13 }}>
                    <strong>{nodeMap.get(inspectedEdge.source)?.label ?? inspectedEdge.source}</strong>{" "}
                    →{" "}
                    <strong>{nodeMap.get(inspectedEdge.target)?.label ?? inspectedEdge.target}</strong>
                  </div>
                  <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 3 }}>
                    Valor exacto acumulado: {formatExactCop(inspectedEdge.total_valor_cop)} · {inspectedEdge.weight_count} vínculo(s)
                  </div>
                </div>
                {inspectedEdge.sample_contract_id && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => onOpenContract(inspectedEdge.sample_contract_id)}
                  >
                    Ver contrato {inspectedEdge.sample_contract_id}
                  </button>
                )}
              </div>
            ) : inspectedNode ? (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <div>
                  <div className="section-label" style={{ marginBottom: 4 }}>
                    Nodo Inspeccionado · {entityTypeLabel(inspectedNode.node_type)}
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span style={{ fontWeight: 700, fontSize: 14 }}>{inspectedNode.label}</span>
                    <SeverityBadge severity={inspectedNode.risk_tier} />
                    {inspectedNode.sanctioned && (
                      <span className="badge badge-critical">Sanción PACO</span>
                    )}
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 3 }}>
                    ID: {inspectedNode.id}
                  </div>
                </div>
                {inspectedNode.id !== graph?.center_entity_id && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setSelectedEntityId(inspectedNode.id)}
                  >
                    Centrar grafo en esta entidad
                  </button>
                )}
              </div>
            ) : (
              <div className="panel-meta">
                Haga clic en cualquier nodo o arista del grafo para inspeccionar montos exactos COP y contratos asociados.
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
