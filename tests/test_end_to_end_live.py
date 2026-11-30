"""Full end-to-end integration test coupling DE -> DS -> FastAPI SWE over real DuckDB Gold tables."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from data_engineering.orchestration.pipeline import run_de_pipeline
from data_science.run_batch import run_ds_batch
from software.backend.app.config import Settings
from software.backend.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_full_three_track_end_to_end_integration(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "secop.duckdb"
    fixtures_dir = REPO_ROOT / "fixtures"

    # Track 1: Data Engineering (Bronze Parquet -> dbt build/test -> Gold)
    de_result = run_de_pipeline(fixtures_dir=fixtures_dir, data_dir=data_dir)
    assert de_result["status"] == "SUCCESS"
    assert de_result["warehouse"]["table_row_counts"]["gold_contracts"] == 220
    assert de_result["warehouse"]["table_row_counts"]["gold_entity_summary"] == 10

    # Track 2: Data Science (Entity Resolution + Red Flags + Hybrid Search Index)
    ds_result = run_ds_batch(db_path=db_path, data_dir=data_dir, fixtures_dir=fixtures_dir)
    assert ds_result["table_counts"]["gold_red_flags"] == 30
    assert ds_result["evals"]["entity_resolution"]["passed"] is True
    assert ds_result["evals"]["red_flags"]["passed"] is True
    assert ds_result["evals"]["rag_grounding"]["passed"] is True

    # Track 3: Software Engineering (FastAPI strictly reading Gold DuckDB + DS Hybrid RAG)
    app = create_app(Settings(db_path=db_path, data_dir=data_dir))
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    h = health.json()
    assert h["status"] == "ok"
    assert h["gold_contracts_count"] == 220
    assert h["red_flags_count"] == 30

    summary = client.get("/api/v1/summary")
    assert summary.status_code == 200
    s = summary.json()
    assert s["total_contracts"] == 220
    assert s["total_red_flags"] == 30
    assert isinstance(s["total_value_cop"], str) and s["total_value_cop"].endswith(".00")
    assert isinstance(s["value_at_risk_cop"], str) and s["value_at_risk_cop"].endswith(".00")

    # Verify UT Salud Digital Caribe contract detail + disaggregated UT members + RF-004 flag
    detail = client.get("/api/v1/contracts/CO1.PCCNTR.2026.00213")
    assert detail.status_code == 200
    d = detail.json()
    assert d["es_consorcio_ut"] is True
    assert len(d["ut_members"]) == 3
    assert any(rf["rule_id"] == "RF-004" for rf in d["red_flags"])
    assert len(d["lineage_hash"]) == 64

    # Verify Entity Graph for UT Salud Digital Caribe (ENT-901700222)
    graph = client.get("/api/v1/entities/ENT-901700222/graph")
    assert graph.status_code == 200
    g = graph.json()
    assert g["center_entity_id"] == "ENT-901700222"
    assert len(g["nodes"]) >= 4
    assert any(e["relation_type"] == "MEMBER_OF" for e in g["edges"])

    # Verify Grounded Forensic RAG over live FastAPI endpoint
    rag_ok = client.post(
        "/api/v1/rag/query",
        json={
            "question": "¿Qué contratos de malla vial en Medellín presentan sobrecosto por adiciones superiores al 50%?",
            "departamento": "Antioquia",
            "only_flagged": True,
        },
    )
    assert rag_ok.status_code == 200
    r_ok = rag_ok.json()
    assert r_ok["grounded"] is True
    assert len(r_ok["citations"]) >= 1
    assert r_ok["citations"][0]["id_contrato"] == "CO1.PCCNTR.2026.00198"

    # Verify Safe Refusal on out-of-scope question
    rag_refuse = client.post(
        "/api/v1/rag/query",
        json={"question": "¿Qué contratos de cohetes espaciales orbitales firmó Marte en 1995?"},
    )
    assert rag_refuse.status_code == 200
    r_ref = rag_refuse.json()
    assert r_ref["grounded"] is False
    assert r_ref["citations"] == []
    assert r_ref["refusal_reason"]
