import { useEffect, useMemo, useState } from "react";
import { apiClient } from "../api/client";
import type {
  CompetencyQuestionMeta,
  CompetencyQuestionRunResponse,
  EntityGraphResponse,
  EntityListResponse,
  EntityType,
  GraphEdge,
  GraphNode,
  ProfileTarget,
  ResolvedEntityItem,
  RiskTier,
} from "../types/api";
import {
  entityTypeLabel,
  formatCompactCop,
  formatExactCop,
  shortHash,
} from "../utils/format";
import { SeverityBadge } from "./SeverityBadge";

interface EntitiesGraphViewProps {
  initialEntityId?: string | null;
  onOpenContract: (idContrato: string) => void;
  onOpenProfile?: (target: ProfileTarget) => void;
}

interface PositionedNode extends GraphNode {
  x: number;
  y: number;
}

const ALL_NODE_TYPES = [
  { id: "BUYER", label: "Comprador", code: "ENT", color: "#1E3A5F" },
  { id: "SUPPLIER", label: "Proveedor", code: "PRO", color: "#4B5563" },
  { id: "CONSORTIUM_UT", label: "Consorcio / UT", code: "UT", color: "#0F4C5C" },
  { id: "MUNICIPALITY", label: "Municipio", code: "MUN", color: "#2F6F4E" },
  { id: "UNSPSC_SECTOR", label: "UNSPSC", code: "UNS", color: "#6D4C41" },
  { id: "PACO_SANCTION", label: "Sanción PACO", code: "PAC", color: "#B91C1C" },
] as const;

function nodeMetaForType(nodeType: string): { code: string; color: string } {
  const match = ALL_NODE_TYPES.find((t) => t.id === nodeType);
  if (match) return { code: match.code, color: match.color };
  return { code: "NOD", color: "#4B5563" };
}

function computeDeterministicLayout(
  nodes: GraphNode[],
  centerEntityId: string
): PositionedNode[] {
  const width = 820;
  const height = 460;
  const buyers = nodes.filter((n) => n.node_type === "BUYER");
  const consortiums = nodes.filter((n) => n.node_type === "CONSORTIUM_UT");
  const suppliers = nodes.filter((n) => n.node_type === "SUPPLIER");
  const contextual = nodes.filter(
    (n) =>
      n.node_type !== "BUYER" &&
      n.node_type !== "CONSORTIUM_UT" &&
      n.node_type !== "SUPPLIER"
  );

  // If primary 3-tier procurement structure exists and no extra contextual types overwhelm
  if (buyers.length > 0 && consortiums.length > 0 && suppliers.length > 0 && contextual.length <= 4) {
    const columns: { nodes: GraphNode[]; x: number }[] = [
      { nodes: buyers, x: 130 },
      { nodes: consortiums, x: 370 },
      { nodes: suppliers, x: 600 },
    ];
    if (contextual.length > 0) {
      columns.push({ nodes: contextual, x: 745 });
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

  // Radial layout around centerEntityId
  const center = nodes.find((n) => n.id === centerEntityId);
  const others = nodes.filter((n) => n.id !== centerEntityId);
  const positioned: PositionedNode[] = [];
  if (center) {
    positioned.push({ ...center, x: width / 2, y: height / 2 });
  }
  const radiusX = 285;
  const radiusY = 170;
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

function truncateLabel(label: string, maxLen = 24): string {
  return label.length > maxLen ? `${label.slice(0, maxLen - 1)}…` : label;
}

function downloadRowsAsCsv(filename: string, columns: string[], rows: Record<string, unknown>[]) {
  const escapeCell = (val: unknown): string => {
    const s = val === null || val === undefined ? "" : String(val);
    if (s.includes(",") || s.includes('"') || s.includes("\n")) {
      return `"${s.replace(/"/g, '""')}"`;
    }
    return s;
  };
  const header = columns.map(escapeCell).join(",");
  const body = rows
    .map((r) => columns.map((c) => escapeCell(r[c])).join(","))
    .join("\n");
  const blob = new Blob([`${header}\n${body}\n`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function EntitiesGraphView({
  initialEntityId = null,
  onOpenContract,
  onOpenProfile,
}: EntitiesGraphViewProps) {
  const [subTab, setSubTab] = useState<"graph" | "cq">("graph");

  // Graph state
  const [entityType, setEntityType] = useState<EntityType | "">("");
  const [riskTier, setRiskTier] = useState<RiskTier | "">("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedQ, setAppliedQ] = useState("");
  const [enabledNodeTypes, setEnabledNodeTypes] = useState<Set<string>>(
    () => new Set(ALL_NODE_TYPES.map((t) => t.id))
  );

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

  // Competency Questions state
  const [questions, setQuestions] = useState<CompetencyQuestionMeta[]>([]);
  const [cqLoadingList, setCqLoadingList] = useState(false);
  const [selectedCqId, setSelectedCqId] = useState<string | null>(null);
  const [cqResult, setCqResult] = useState<CompetencyQuestionRunResponse | null>(null);
  const [cqRunning, setCqRunning] = useState(false);
  const [cqError, setCqError] = useState<string | null>(null);
  const [showSql, setShowSql] = useState(true);

  useEffect(() => {
    if (initialEntityId) {
      setSelectedEntityId(initialEntityId);
      setSubTab("graph");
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
          setListError(
            err instanceof Error ? err.message : "Error cargando entidades resueltas"
          );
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

  useEffect(() => {
    if (subTab !== "cq" || questions.length > 0) return;
    let active = true;
    setCqLoadingList(true);
    apiClient
      .listCompetencyQuestions()
      .then((res) => {
        if (!active) return;
        setQuestions(res.items);
        if (res.items.length > 0) {
          void executeCq(res.items[0].question_id);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setCqError(
            err instanceof Error ? err.message : "Error cargando preguntas de competencia"
          );
        }
      })
      .finally(() => {
        if (active) setCqLoadingList(false);
      });
    return () => {
      active = false;
    };
  }, [subTab, questions.length]);

  const executeCq = async (qid: string) => {
    setSelectedCqId(qid);
    setCqRunning(true);
    setCqError(null);
    try {
      const res = await apiClient.runCompetencyQuestion(qid);
      setCqResult(res);
    } catch (err: unknown) {
      setCqError(
        err instanceof Error ? err.message : `Error ejecutando pregunta ${qid}`
      );
    } finally {
      setCqRunning(false);
    }
  };

  const toggleNodeType = (typeId: string) => {
    setEnabledNodeTypes((prev) => {
      const next = new Set(prev);
      if (next.has(typeId)) {
        if (next.size > 1) next.delete(typeId);
      } else {
        next.add(typeId);
      }
      return next;
    });
  };

  const visibleNodes = useMemo(() => {
    if (!graph) return [];
    return graph.nodes.filter(
      (n) => n.id === graph.center_entity_id || enabledNodeTypes.has(n.node_type)
    );
  }, [graph, enabledNodeTypes]);

  const visibleNodeIds = useMemo(
    () => new Set(visibleNodes.map((n) => n.id)),
    [visibleNodes]
  );

  const visibleEdges = useMemo(() => {
    if (!graph) return [];
    return graph.edges.filter(
      (e) => visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target)
    );
  }, [graph, visibleNodeIds]);

  const positionedNodes = useMemo(
    () =>
      graph ? computeDeterministicLayout(visibleNodes, graph.center_entity_id) : [],
    [graph, visibleNodes]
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

  const openNodeProfile = (node: GraphNode) => {
    if (!onOpenProfile) return;
    if (node.node_type === "BUYER") {
      onOpenProfile({ type: "buyer", id: node.id });
    } else if (node.node_type === "SUPPLIER" || node.node_type === "CONSORTIUM_UT") {
      onOpenProfile({ type: "supplier", id: node.id });
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Grafo Contractual y Preguntas de Competencia (TED Open Data)</h1>
          <p className="page-subtitle">
            Red relacional de entidades, Consorcios/UT, municipios DIVIPOLA, sectores UNSPSC y sanciones PACO + consultas SQL auditables con hash SHA-256.
          </p>
        </div>
        <div className="segmented" role="tablist" aria-label="Vista de grafo o consultas">
          <button
            id="subtab-contract-graph"
            type="button"
            role="tab"
            aria-selected={subTab === "graph"}
            className={subTab === "graph" ? "active" : ""}
            onClick={() => setSubTab("graph")}
          >
            Grafo Contractual ({entities?.total ?? 0})
          </button>
          <button
            id="subtab-competency-questions"
            type="button"
            role="tab"
            aria-selected={subTab === "cq"}
            className={subTab === "cq" ? "active" : ""}
            onClick={() => setSubTab("cq")}
          >
            Preguntas de Competencia (6 SQL)
          </button>
        </div>
      </div>

      {subTab === "graph" ? (
        <>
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
                <span className="panel-meta">Ordenadas por riesgo</span>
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
                  <h2 className="panel-title">Subgrafo Relacional Multi-Entidad</h2>
                  <div className="panel-meta mono">
                    {graph
                      ? `Centro: ${graph.center_entity_id} · ${visibleNodes.length} nodos · ${visibleEdges.length} aristas`
                      : "Seleccione una entidad"}
                  </div>
                </div>
                {selectedEntityRecord && onOpenProfile && (
                  <button
                    type="button"
                    className="btn"
                    style={{ height: 28, fontSize: 12 }}
                    onClick={() =>
                      onOpenProfile({
                        type: selectedEntityRecord.entity_type === "BUYER" ? "buyer" : "supplier",
                        id:
                          selectedEntityRecord.entity_type === "BUYER"
                            ? selectedEntityRecord.nit_canonical
                            : selectedEntityRecord.entity_id,
                      })
                    }
                  >
                    Abrir Perfil 360° ↗
                  </button>
                )}
              </div>

              {/* 6-type Node Filter Pills */}
              <div className="graph-legend" style={{ justifyContent: "space-between", alignItems: "center" }}>
                <div className="pill-row">
                  {ALL_NODE_TYPES.map((nt) => {
                    const active = enabledNodeTypes.has(nt.id);
                    return (
                      <button
                        key={nt.id}
                        type="button"
                        className={`pill-btn ${active ? "active" : ""}`}
                        style={{
                          padding: "3px 9px",
                          fontSize: 11.5,
                          backgroundColor: active ? nt.color : undefined,
                          borderColor: active ? nt.color : undefined,
                        }}
                        onClick={() => toggleNodeType(nt.id)}
                      >
                        {nt.label}
                      </button>
                    );
                  })}
                </div>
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

                    {visibleEdges.map((edge, idx) => {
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
                            strokeDasharray={
                              edge.relation_type === "MEMBER_OF" ||
                              edge.relation_type === "SANCTIONED_BY"
                                ? "5 3"
                                : undefined
                            }
                            markerEnd={isHighlighted ? "url(#arrow-active)" : "url(#arrow-default)"}
                          />
                          <rect
                            x={midX - 58}
                            y={midY - 11}
                            width={116}
                            height={19}
                            rx={3}
                            fill="#FFFFFF"
                            stroke={isHighlighted ? "#0F4C5C" : "#DFDCD2"}
                            strokeWidth={1}
                          />
                          <text
                            x={midX}
                            y={midY + 2}
                            textAnchor="middle"
                            fontSize="9.5"
                            fontFamily="IBM Plex Mono, monospace"
                            fill={isHighlighted ? "#0F4C5C" : "#374151"}
                            fontWeight={isHighlighted ? 600 : 500}
                          >
                            {formatCompactCop(edge.total_valor_cop)}
                          </text>
                        </g>
                      );
                    })}

                    {positionedNodes.map((node) => {
                      const isCenter = node.id === graph.center_entity_id;
                      const isCritical = node.sanctioned || node.risk_tier === "CRITICAL";
                      const isActive =
                        inspectedNode?.id === node.id || hoveredNodeId === node.id;
                      const meta = nodeMetaForType(node.node_type);
                      const fillColor =
                        isCritical && node.node_type === "SUPPLIER" ? "#B91C1C" : meta.color;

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
                          ) : node.node_type === "PACO_SANCTION" ? (
                            <polygon
                              points="0,-19 19,15 -19,15"
                              fill={fillColor}
                              stroke="#FFFFFF"
                              strokeWidth={2}
                            />
                          ) : node.node_type === "MUNICIPALITY" || node.node_type === "UNSPSC_SECTOR" ? (
                            <rect
                              x={-18}
                              y={-14}
                              width={36}
                              height={28}
                              rx={10}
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
                            fontSize="9.5"
                            fontWeight={700}
                            fontFamily="IBM Plex Mono, monospace"
                            fill="#FFFFFF"
                          >
                            {meta.code}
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
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {onOpenProfile &&
                        (inspectedNode.node_type === "BUYER" ||
                          inspectedNode.node_type === "SUPPLIER" ||
                          inspectedNode.node_type === "CONSORTIUM_UT") && (
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => openNodeProfile(inspectedNode)}
                          >
                            Perfil 360° ↗
                          </button>
                        )}
                      {inspectedNode.id !== graph?.center_entity_id &&
                        (inspectedNode.node_type === "BUYER" ||
                          inspectedNode.node_type === "SUPPLIER" ||
                          inspectedNode.node_type === "CONSORTIUM_UT") && (
                          <button
                            type="button"
                            className="btn"
                            onClick={() => setSelectedEntityId(inspectedNode.id)}
                          >
                            Centrar grafo
                          </button>
                        )}
                    </div>
                  </div>
                ) : (
                  <div className="panel-meta">
                    Haga clic en cualquier nodo o arista del grafo para inspeccionar montos exactos COP y contratos asociados.
                  </div>
                )}
              </div>
            </section>
          </div>
        </>
      ) : (
        /* TED Open Data Service Competency Questions Sub-Tab */
        <div className="grid-entities">
          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Catálogo de Preguntas de Competencia</h2>
              <span className="panel-meta mono">Solo lectura · SHA-256</span>
            </div>
            <div className="entity-list-scroll">
              {cqLoadingList && (
                <div className="state-banner">Cargando catálogo de consultas...</div>
              )}
              {questions.map((q) => {
                const active = selectedCqId === q.question_id;
                return (
                  <div
                    key={q.question_id}
                    className={`entity-row ${active ? "selected" : ""}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => void executeCq(q.question_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        void executeCq(q.question_id);
                      }
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                      <span className="mono" style={{ fontWeight: 700, color: "var(--accent-teal)" }}>
                        {q.question_id}
                      </span>
                      <span className="badge badge-slate">{q.inspired_by}</span>
                    </div>
                    <div className="cell-primary" style={{ fontSize: 13 }}>
                      {q.title}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                      {q.description}
                    </div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--ink-tertiary)" }}>
                      {q.category} · SQL {shortHash(q.sql_hash)}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <div>
                <h2 className="panel-title">
                  {cqResult
                    ? `${cqResult.question_id} — ${cqResult.title}`
                    : "Seleccione una Pregunta de Competencia"}
                </h2>
                {cqResult && (
                  <div className="panel-meta mono">
                    {cqResult.row_count} fila(s) · {cqResult.elapsed_ms.toFixed(2)} ms · SHA-256{" "}
                    {shortHash(cqResult.sql_hash)} · Corte {cqResult.dataset_version}
                  </div>
                )}
              </div>
              {cqResult && (
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn"
                    style={{ height: 28, fontSize: 12 }}
                    onClick={() => setShowSql((s) => !s)}
                  >
                    {showSql ? "Ocultar SQL" : "Ver SQL Auditable"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ height: 28, fontSize: 12 }}
                    onClick={() =>
                      downloadRowsAsCsv(
                        `${cqResult.question_id.toLowerCase()}_${cqResult.cutoff_date || "export"}.csv`,
                        cqResult.columns,
                        cqResult.rows
                      )
                    }
                  >
                    ↓ Exportar CSV
                  </button>
                </div>
              )}
            </div>

            <div className="panel-body">
              {cqError && <div className="alert-banner">{cqError}</div>}
              {cqRunning && (
                <div className="state-banner">Ejecutando consulta SQL auditable en DuckDB...</div>
              )}

              {!cqRunning && cqResult && (
                <>
                  {showSql && (
                    <div style={{ marginBottom: 14 }}>
                      <div className="section-label">SQL Determinístico (SHA-256: {cqResult.sql_hash})</div>
                      <pre className="code-block mono" style={{ maxHeight: 200 }}>
                        {cqResult.sql_query}
                      </pre>
                    </div>
                  )}

                  {cqResult.rows.length === 0 ? (
                    <div className="state-banner">
                      La consulta se ejecutó correctamente pero no encontró filas coincidentes en este corte.
                    </div>
                  ) : (
                    <div className="table-wrap" style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)" }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            {cqResult.columns.map((col) => (
                              <th key={col}>{col}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {cqResult.rows.map((row, idx) => (
                            <tr key={idx}>
                              {cqResult.columns.map((col) => {
                                const val = row[col];
                                const strVal =
                                  val === null || val === undefined
                                    ? "—"
                                    : typeof val === "boolean"
                                      ? val
                                        ? "SÍ"
                                        : "NO"
                                      : String(val);
                                const isContractId = col === "id_contrato" && strVal !== "—";
                                return (
                                  <td key={col} className="mono" style={{ fontSize: 12 }}>
                                    {isContractId ? (
                                      <button
                                        type="button"
                                        className="link-id"
                                        onClick={() => onOpenContract(strVal)}
                                      >
                                        {strVal}
                                      </button>
                                    ) : (
                                      strVal
                                    )}
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
