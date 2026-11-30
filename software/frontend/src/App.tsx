import { useEffect, useMemo, useState } from "react";
import { apiClient } from "./api/client";
import { ContractDrawer } from "./components/ContractDrawer";
import { ContractsView } from "./components/ContractsView";
import { EntitiesGraphView } from "./components/EntitiesGraphView";
import { OverviewView } from "./components/OverviewView";
import { RedFlagsView } from "./components/RedFlagsView";
import { SearchRagView } from "./components/SearchRagView";
import type { ExecutiveSummary, HealthResponse, RiskTier } from "./types/api";

type ActiveTab = "overview" | "contracts" | "entities" | "red-flags" | "search-rag";

const NAV_ITEMS: { id: ActiveTab; label: string }[] = [
  { id: "overview", label: "Resumen Ejecutivo" },
  { id: "contracts", label: "Explorador de Contratos" },
  { id: "entities", label: "Grafo de Entidades y UT" },
  { id: "red-flags", label: "Consola de Alertas (Ley 80/1150)" },
  { id: "search-rag", label: "Buscador Híbrido y RAG" },
];

export function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("overview");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [summary, setSummary] = useState<ExecutiveSummary | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [summaryError, setSummaryError] = useState<string | null>(null);

  const [drawerContractId, setDrawerContractId] = useState<string | null>(null);
  const [selectedDeptFilter, setSelectedDeptFilter] = useState<string>("");
  const [selectedSeverityFilter, setSelectedSeverityFilter] = useState<RiskTier | "">("");
  const [focusedEntityId, setFocusedEntityId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setSummaryLoading(true);
    setSummaryError(null);

    Promise.all([apiClient.getHealth(), apiClient.getSummary()])
      .then(([healthData, summaryData]) => {
        if (!active) return;
        setHealth(healthData);
        setSummary(summaryData);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setSummaryError(
          err instanceof Error
            ? err.message
            : "No fue posible conectar con SECOP Intelligence API"
        );
      })
      .finally(() => {
        if (active) setSummaryLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const departments = useMemo(
    () => (summary ? summary.by_department.map((d) => d.departamento) : []),
    [summary]
  );

  const modalities = useMemo(
    () => (summary ? summary.by_modality.map((m) => m.modalidad) : []),
    [summary]
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <div className="brand-mark" aria-hidden="true">
              SI
            </div>
            <div>
              <div className="brand-title">SECOP Intelligence</div>
              <div className="brand-subtitle">Auditoría Forense · Colombia</div>
            </div>
          </div>

          <nav className="nav-tabs" aria-label="Navegación principal">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                id={`nav-tab-${item.id}`}
                type="button"
                className={`nav-tab ${activeTab === item.id ? "active" : ""}`}
                onClick={() => setActiveTab(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <div className="lineage-pill" title="Linaje del corte activo en capa Gold DuckDB">
            <span
              className={`status-dot ${health?.status === "ok" ? "" : "degraded"}`}
              aria-hidden="true"
            />
            <span className="mono">
              {health?.dataset_version ?? "sin conexión"}
              {health?.cutoff_date ? ` · ${health.cutoff_date}` : ""}
            </span>
          </div>
        </div>
      </header>

      <main className="main-container">
        {activeTab === "overview" && (
          <OverviewView
            summary={summary}
            loading={summaryLoading}
            error={summaryError}
            onSelectDepartment={(dept) => {
              setSelectedDeptFilter(dept);
              setActiveTab("contracts");
            }}
            onSelectSeverity={(sev) => {
              setSelectedSeverityFilter(sev);
              setActiveTab("red-flags");
            }}
          />
        )}

        {activeTab === "contracts" && (
          <ContractsView
            departments={departments}
            modalities={modalities}
            initialDepartamento={selectedDeptFilter}
            onOpenContract={(id) => setDrawerContractId(id)}
          />
        )}

        {activeTab === "entities" && (
          <EntitiesGraphView
            initialEntityId={focusedEntityId}
            onOpenContract={(id) => setDrawerContractId(id)}
          />
        )}

        {activeTab === "red-flags" && (
          <RedFlagsView
            departments={departments}
            initialSeverity={selectedSeverityFilter}
            onOpenContract={(id) => setDrawerContractId(id)}
          />
        )}

        {activeTab === "search-rag" && (
          <SearchRagView
            departments={departments}
            onOpenContract={(id) => setDrawerContractId(id)}
          />
        )}
      </main>

      <footer className="footer">
        <div className="footer-inner">
          <span>
            SECOP Intelligence · Arquitectura Contract-First · Finanzas exactas DECIMAL(18,2)
          </span>
          <span className="mono">
            {health
              ? `${health.gold_contracts_count} contratos Gold · ${health.red_flags_count} alertas`
              : "API v1.0.0"}
          </span>
        </div>
      </footer>

      <ContractDrawer
        contractId={drawerContractId}
        onClose={() => setDrawerContractId(null)}
        onInspectEntity={(entityId) => {
          setFocusedEntityId(entityId);
          setActiveTab("entities");
        }}
      />
    </div>
  );
}

export default App;
