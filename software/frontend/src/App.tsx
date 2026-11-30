import { useEffect, useMemo, useState } from "react";
import { apiClient } from "./api/client";
import { ContractDrawer } from "./components/ContractDrawer";
import { ContractsView } from "./components/ContractsView";
import { DataQualityView } from "./components/DataQualityView";
import { EntitiesGraphView } from "./components/EntitiesGraphView";
import { GoodProcurementView } from "./components/GoodProcurementView";
import { MarketsView } from "./components/MarketsView";
import { ProfileDrawer } from "./components/ProfileDrawer";
import { RedFlagsView } from "./components/RedFlagsView";
import { SearchRagView } from "./components/SearchRagView";
import { SpendingExplorerView } from "./components/SpendingExplorerView";
import type {
  ExecutiveSummary,
  HealthResponse,
  ProfileTarget,
  RiskTier,
} from "./types/api";

type ActiveTab =
  | "spending"
  | "markets"
  | "good-procurement"
  | "contracts"
  | "graph"
  | "red-flags"
  | "data-quality"
  | "search-rag";

const NAV_ITEMS: { id: ActiveTab; label: string }[] = [
  { id: "spending", label: "Gasto y Mapa" },
  { id: "markets", label: "Mercados (HHI)" },
  { id: "good-procurement", label: "Buena Contratación" },
  { id: "contracts", label: "Contratos y OCDS" },
  { id: "graph", label: "Grafo y Consultas" },
  { id: "red-flags", label: "Alertas Ley 80" },
  { id: "data-quality", label: "Calidad (PPDS)" },
  { id: "search-rag", label: "RAG Forense" },
];

export function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("spending");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [summary, setSummary] = useState<ExecutiveSummary | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [summaryError, setSummaryError] = useState<string | null>(null);

  const [drawerContractId, setDrawerContractId] = useState<string | null>(null);
  const [profileTarget, setProfileTarget] = useState<ProfileTarget | null>(null);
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

  const openContract = (idContrato: string) => {
    setProfileTarget(null);
    setDrawerContractId(idContrato);
  };

  const openProfile = (target: ProfileTarget) => {
    setDrawerContractId(null);
    setProfileTarget(target);
  };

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
              <div className="brand-subtitle">Modo Colombia · Auditoría Forense</div>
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
        {activeTab === "spending" && (
          <SpendingExplorerView
            summary={summary}
            summaryLoading={summaryLoading}
            summaryError={summaryError}
            onFilterContractsByDepartment={(dept) => {
              setSelectedDeptFilter(dept);
              setActiveTab("contracts");
            }}
            onSelectSeverity={(sev) => {
              setSelectedSeverityFilter(sev);
              setActiveTab("red-flags");
            }}
            onOpenProfile={openProfile}
          />
        )}

        {activeTab === "markets" && (
          <MarketsView onOpenProfile={openProfile} />
        )}

        {activeTab === "good-procurement" && (
          <GoodProcurementView onOpenProfile={openProfile} />
        )}

        {activeTab === "contracts" && (
          <ContractsView
            departments={departments}
            modalities={modalities}
            initialDepartamento={selectedDeptFilter}
            onOpenContract={openContract}
            onOpenProfile={openProfile}
          />
        )}

        {activeTab === "graph" && (
          <EntitiesGraphView
            initialEntityId={focusedEntityId}
            onOpenContract={openContract}
            onOpenProfile={openProfile}
          />
        )}

        {activeTab === "red-flags" && (
          <RedFlagsView
            departments={departments}
            initialSeverity={selectedSeverityFilter}
            onOpenContract={openContract}
            onOpenProfile={openProfile}
          />
        )}

        {activeTab === "data-quality" && (
          <DataQualityView onOpenProfile={openProfile} />
        )}

        {activeTab === "search-rag" && (
          <SearchRagView
            departments={departments}
            onOpenContract={openContract}
          />
        )}
      </main>

      <footer className="footer">
        <div className="footer-inner">
          <span>
            SECOP Intelligence · Modo Colombia · OCDS 1.1 · USAspending · TED · Opentender · PPDS · Finanzas exactas DECIMAL(18,2)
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
          setActiveTab("graph");
        }}
        onOpenProfile={openProfile}
      />

      <ProfileDrawer
        target={profileTarget}
        onClose={() => setProfileTarget(null)}
        onOpenContract={openContract}
        onSwitchProfile={(next) => setProfileTarget(next)}
        onInspectInGraph={(entityId) => {
          setFocusedEntityId(entityId);
          setActiveTab("graph");
        }}
      />
    </div>
  );
}

export default App;
