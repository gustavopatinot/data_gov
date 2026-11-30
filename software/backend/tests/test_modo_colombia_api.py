"""Contract integration tests for all 11 Modo Colombia v2 endpoints.

Validates:
  - GET /api/v1/spending/explorer (dimensions + filters + map_departments with 2-digit DIVIPOLA)
  - GET /api/v1/markets (HHI concentration, CR4, single-bidder %, dominant supplier)
  - GET /api/v1/scores/good-procurement (live Decimal recalculation with custom weights)
  - GET /api/v1/buyers/{nit_entidad} (360° Agency Profile + 404)
  - GET /api/v1/suppliers/{entity_id} (360° Recipient Profile + UT memberships + 404)
  - GET /api/v1/contracts/{id_contrato}/ocds (OCDS 1.1 5-stage release package + 404)
  - GET /api/v1/ocds/package (filtered batch OCDS 1.1 release package)
  - GET /api/v1/export/contracts (CSV & JSON Download Center + Content-Disposition + lineage)
  - GET /api/v1/competency-questions & POST /api/v1/competency-questions/{id}/run (CQ-01..CQ-06 + 404)
  - GET /api/v1/data-quality (PPDS 5 explicit business rules + source/buyer completeness)
  - Multi-type Contract Graph (BUYER, SUPPLIER, CONSORTIUM_UT, MUNICIPALITY, UNSPSC_SECTOR, PACO_SANCTION)
  - Strict zero-float monetary serialization across EVERY v2 JSON response.
"""

from __future__ import annotations

import csv
import io
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
from fastapi.testclient import TestClient

from software.backend.app.config import Settings
from software.backend.app.main import create_app
from software.backend.tests.test_api_contract import _seed_contract_gold_db

DECIMAL_STR_RE = re.compile(r"^-?\d+\.\d{2}$")

V2_MONETARY_FIELDS = {
    "valor_contrato",
    "valor_adiciones",
    "valor_total",
    "valor_pagado",
    "presupuesto_oficial",
    "ratio_adiciones_pct",
    "total_value_cop",
    "total_additions_cop",
    "value_at_risk_cop",
    "valor_total_cop",
    "valor_adiciones_cop",
    "valor_participacion_cop",
    "porcentaje_participacion",
    "total_valor_cop",
    "metric_value",
    "threshold_value",
    "share_pct",
    "good_procurement_score",
    "transparency_score",
    "integrity_score",
    "hhi_index",
    "avg_hhi",
    "top4_share_pct",
    "single_bidder_pct",
    "direct_contracting_pct",
    "consortium_share_pct",
    "avg_good_procurement_score",
    "avg_single_bidder_pct",
    "avg_direct_contracting_pct",
    "avg_transparency_score",
    "avg_integrity_score",
    "pct_contratacion_directa",
    "pct_complete_fields",
    "pct_valid_dian_dv",
    "pct_open_competition",
    "pct_multi_bidder",
    "rf001_rate_pct",
    "rf002_rate_pct",
    "rf003_rate_pct",
    "rf004_rate_pct",
    "rf005_rate_pct",
    "global_quality_score",
    "completeness_pct",
    "valid_dian_dv_pct",
    "leading_zeros_preserved_pct",
    "exact_decimal_pct",
    "overall_quality_score",
    "pass_rate_pct",
    "amount",
}


def _assert_no_v2_monetary_floats(payload: Any, path: str = "$") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            child_path = f"{path}.{key}"
            if key in V2_MONETARY_FIELDS:
                if isinstance(value, dict) and "amount" in value:
                    # OCDS nested amount object {amount: "...", currency: "COP"}
                    _assert_no_v2_monetary_floats(value, child_path)
                else:
                    assert isinstance(value, str), (
                        f"Monetary/decimal field {child_path} must be str, got "
                        f"{type(value).__name__}: {value!r}"
                    )
                    assert DECIMAL_STR_RE.match(value), (
                        f"Monetary/decimal field {child_path} invalid DECIMAL(18,2): {value!r}"
                    )
            else:
                _assert_no_v2_monetary_floats(value, child_path)
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            _assert_no_v2_monetary_floats(item, f"{path}[{idx}]")


@pytest.fixture()
def v2_client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "secop_modo_colombia_test.duckdb"
    _seed_contract_gold_db(db_path)

    # Enrich graph with extended TED node types and mark one UT member sanctioned for CQ-02
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            UPDATE gold_resolved_entities
            SET tiene_sancion_paco = TRUE
            WHERE entity_id = 'ENT-SUP-002'
            """
        )
        conn.execute(
            """
            INSERT INTO gold_entity_graph_edges VALUES
            ('EDGE-004', 'ENT-BUYER-001', 'Alcaldía de Medellín', 'BUYER',
             'MUN-05001', 'Medellín (05001)', 'MUNICIPALITY',
             'LOCATED_IN', 1, 720000000.00, 'CO1.PCCNTR.2026.00191'),
            ('EDGE-005', 'ENT-BUYER-001', 'Alcaldía de Medellín', 'BUYER',
             'UNSPSC-72101500', '72101500 · Infraestructura Vial', 'UNSPSC_SECTOR',
             'PROCURES_IN', 1, 720000000.00, 'CO1.PCCNTR.2026.00191'),
            ('EDGE-006', 'ENT-SUP-003', 'INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.', 'SUPPLIER',
             'PACO-SIRI-900999888', 'Inhabilidad SIRI-PACO #2026-01', 'PACO_SANCTION',
             'SANCTIONED_BY', 1, 180000000.50, 'CO1.PCCNTR.2026.00210')
            """
        )
    finally:
        conn.close()

    app = create_app(Settings(db_path=db_path, data_dir=tmp_path))
    return TestClient(app)


def test_spending_explorer_dimensions_and_map(v2_client: TestClient) -> None:
    for dim in ("region", "departamento", "entidad", "sector", "modalidad"):
        resp = v2_client.get("/api/v1/spending/explorer", params={"dimension": dim})
        assert resp.status_code == 200
        body = resp.json()
        _assert_no_v2_monetary_floats(body)
        assert body["dimension"] == dim
        assert body["total_contracts"] == 3
        assert body["total_value_cop"] == "1000000000.50"
        assert len(body["nodes"]) >= 1
        assert len(body["map_departments"]) == 3

        dept_codes = {d["departamento"]: d["codigo_departamento"] for d in body["map_departments"]}
        assert dept_codes["Antioquia"] == "05"
        assert dept_codes["Atlántico"] == "08"
        assert dept_codes["Bolívar"] == "13"

    # Filtered by departamento
    filtered = v2_client.get(
        "/api/v1/spending/explorer",
        params={"dimension": "entidad", "departamento": "Antioquia"},
    )
    assert filtered.status_code == 200
    fdata = filtered.json()
    _assert_no_v2_monetary_floats(fdata)
    assert fdata["total_contracts"] == 1
    assert fdata["total_value_cop"] == "720000000.00"
    assert fdata["nodes"][0]["key"] == "890905211-1"
    assert fdata["nodes"][0]["share_pct"] == "100.00"


def test_markets_analysis_hhi_and_leading_zeros(v2_client: TestClient) -> None:
    resp = v2_client.get("/api/v1/markets")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_v2_monetary_floats(body)

    assert len(body["sectors"]) == 3
    by_unspsc = {s["codigo_unspsc"]: s for s in body["sectors"]}
    assert "01010100" in by_unspsc
    assert by_unspsc["01010100"]["hhi_index"] == "10000.00"
    assert by_unspsc["01010100"]["hhi_tier"] == "HIGH_CONCENTRATION"
    assert by_unspsc["01010100"]["direct_contracting_pct"] == "100.00"
    assert by_unspsc["01010100"]["top_supplier_entity_id"] == "ENT-SUP-003"
    assert by_unspsc["72101500"]["consortium_share_pct"] == "100.00"


def test_good_procurement_scores_interactive_weights(v2_client: TestClient) -> None:
    default_resp = v2_client.get("/api/v1/scores/good-procurement")
    assert default_resp.status_code == 200
    default_body = default_resp.json()
    _assert_no_v2_monetary_floats(default_body)
    assert len(default_body["buyers"]) == 3

    default_by_nit = {b["nit_entidad_norm"]: b for b in default_body["buyers"]}
    # Barranquilla has 0 flags and open multi-bidder contract -> highest score
    assert default_body["buyers"][0]["nit_entidad_norm"] == "890102018-1"
    assert default_by_nit["890102018-1"]["integrity_score"] == "100.00"

    # Now push w_rf001 up to 2.5 and weight integrity at 100% -> Medellín integrity drops sharply
    heavy_rf1 = v2_client.get(
        "/api/v1/scores/good-procurement",
        params={
            "w_transparency": 0,
            "w_integrity": 100,
            "w_rf001": 2.5,
            "w_rf004": 0.0,
        },
    )
    assert heavy_rf1.status_code == 200
    heavy_body = heavy_rf1.json()
    _assert_no_v2_monetary_floats(heavy_body)
    heavy_by_nit = {b["nit_entidad_norm"]: b for b in heavy_body["buyers"]}

    assert Decimal(heavy_by_nit["890905211-1"]["integrity_score"]) < Decimal(
        default_by_nit["890905211-1"]["integrity_score"]
    )
    # With w_rf004=0.0, Cartagena's RF-004 penalty becomes 0 -> integrity_score rises to 100.00
    assert heavy_by_nit["890480184-4"]["integrity_score"] == "100.00"


def test_buyer_profile_360_and_404(v2_client: TestClient) -> None:
    resp = v2_client.get("/api/v1/buyers/890905211-1")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_v2_monetary_floats(body)

    assert body["nit_entidad_norm"] == "890905211-1"
    assert body["nombre_entidad"] == "Alcaldía de Medellín"
    assert body["codigo_divipola"] == "05001"
    assert body["valor_total_cop"] == "720000000.00"
    assert body["valor_adiciones_cop"] == "270000000.00"
    assert len(body["top_suppliers"]) == 1
    assert len(body["by_modality"]) == 1
    assert len(body["monthly_spend"]) == 1
    assert body["monthly_spend"][0]["month"] == "2026-01"
    assert len(body["recent_contracts"]) == 1
    assert len(body["red_flags"]) == 1

    not_found = v2_client.get("/api/v1/buyers/000000000-0")
    assert not_found.status_code == 404


def test_supplier_profile_360_and_404(v2_client: TestClient) -> None:
    resp = v2_client.get("/api/v1/suppliers/ENT-SUP-001")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_v2_monetary_floats(body)

    assert body["entity_id"] == "ENT-SUP-001"
    assert body["nit_canonical"] == "900412881-5"
    assert body["dv_valido"] is True
    assert len(body["aliases"]) == 2
    assert len(body["consortia_memberships"]) == 1
    assert body["consortia_memberships"][0]["consortium_entity_id"] == "ENT-UT-001"
    assert body["consortia_memberships"][0]["porcentaje_participacion"] == "60.00"
    assert len(body["contracts"]) == 2  # direct TVEC contract + Medellín UT contract
    assert len(body["top_buyers"]) == 2

    not_found = v2_client.get("/api/v1/suppliers/ENT-DOES-NOT-EXIST")
    assert not_found.status_code == 404


def test_ocds_single_release_and_batch_package(v2_client: TestClient) -> None:
    resp = v2_client.get("/api/v1/contracts/CO1.PCCNTR.2026.00191/ocds")
    assert resp.status_code == 200
    pkg = resp.json()
    _assert_no_v2_monetary_floats(pkg)

    assert pkg["version"] == "1.1"
    assert pkg["publisher"]["scheme"] == "CO-SECOP-OCDS"
    assert len(pkg["releases"]) == 1

    rel = pkg["releases"][0]
    assert rel["ocid"] == "ocds-col-CO1.PCCNTR.2026.00191"
    assert rel["tag"] == ["planning", "tender", "award", "contract", "implementation"]
    assert rel["initiationType"] == "tender"
    assert rel["language"] == "es"

    # Buyer + Consortium + 2 UT members = 4 parties
    assert len(rel["parties"]) == 4
    ut_parties = [p for p in rel["parties"] if "consortiumMember" in p["roles"]]
    assert len(ut_parties) == 2

    assert rel["planning"]["budget"]["amount"] == {"amount": "460000000.00", "currency": "COP"}
    assert rel["tender"]["items"][0]["classification"]["id"] == "72101500"
    assert rel["awards"][0]["value"] == {"amount": "450000000.00", "currency": "COP"}
    assert rel["contracts"][0]["value"] == {"amount": "720000000.00", "currency": "COP"}
    assert len(rel["contracts"][0]["amendments"]) == 1
    assert rel["contracts"][0]["amendments"][0]["amount"]["amount"] == "270000000.00"
    assert rel["implementation"]["transactions"][0]["value"]["amount"] == "500000000.00"
    assert rel["x_secop_lineage"]["dataset_version"] == "2026.11-cut01"
    assert len(rel["x_secop_lineage"]["red_flags"]) == 1

    missing = v2_client.get("/api/v1/contracts/CO1.MISSING/ocds")
    assert missing.status_code == 404

    batch = v2_client.get("/api/v1/ocds/package", params={"departamento": "Bolívar", "limit": 10})
    assert batch.status_code == 200
    bpkg = batch.json()
    _assert_no_v2_monetary_floats(bpkg)
    assert bpkg["version"] == "1.1"
    assert len(bpkg["releases"]) == 1
    assert bpkg["releases"][0]["tender"]["items"][0]["classification"]["id"] == "01010100"


def test_export_contracts_csv_and_json(v2_client: TestClient) -> None:
    csv_resp = v2_client.get("/api/v1/export/contracts", params={"format": "csv"})
    assert csv_resp.status_code == 200
    assert "attachment;" in csv_resp.headers["content-disposition"]
    assert csv_resp.headers["content-disposition"].endswith('.csv"')

    reader = csv.DictReader(io.StringIO(csv_resp.text))
    rows = list(reader)
    assert len(rows) == 3
    by_id = {r["id_contrato"]: r for r in rows}
    assert by_id["CO1.PCCNTR.2026.00191"]["codigo_divipola"] == "05001"
    assert by_id["CO1.PCCNTR.2026.00191"]["valor_total"] == "720000000.00"
    assert by_id["CO1.PCCNTR.2026.00191"]["dataset_version"] == "2026.11-cut01"
    assert by_id["CO1.PCCNTR.2026.00191"]["cutoff_date"] == "2026-11-15"
    assert len(by_id["CO1.PCCNTR.2026.00191"]["lineage_hash"]) == 64

    json_resp = v2_client.get(
        "/api/v1/export/contracts",
        params={"format": "json", "risk_tier": "CRITICAL"},
    )
    assert json_resp.status_code == 200
    assert "attachment;" in json_resp.headers["content-disposition"]
    assert json_resp.headers["content-disposition"].endswith('.json"')
    jdata = json.loads(json_resp.text)
    _assert_no_v2_monetary_floats(jdata)
    assert jdata["total"] == 2
    assert len(jdata["items"]) == 2


def test_competency_questions_catalog_execution_and_404(v2_client: TestClient) -> None:
    cat_resp = v2_client.get("/api/v1/competency-questions")
    assert cat_resp.status_code == 200
    cat = cat_resp.json()
    assert len(cat["items"]) == 6
    ids = [q["question_id"] for q in cat["items"]]
    assert ids == ["CQ-01", "CQ-02", "CQ-03", "CQ-04", "CQ-05", "CQ-06"]

    for qid in ids:
        run_resp = v2_client.post(f"/api/v1/competency-questions/{qid}/run")
        assert run_resp.status_code == 200
        rdata = run_resp.json()
        assert rdata["question_id"] == qid
        assert len(rdata["sql_hash"]) == 64
        assert rdata["row_count"] == len(rdata["rows"])
        assert rdata["row_count"] >= 1, f"{qid} should return at least 1 row on test DB"
        # Ensure zero float values anywhere in returned decimal cells
        for row in rdata["rows"]:
            for col, val in row.items():
                assert not isinstance(val, float), f"{qid}.{col} returned float {val!r}"
        _assert_no_v2_monetary_floats(rdata)

    missing = v2_client.post("/api/v1/competency-questions/CQ-99/run")
    assert missing.status_code == 404


def test_data_quality_ppds_report(v2_client: TestClient) -> None:
    resp = v2_client.get("/api/v1/data-quality")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_v2_monetary_floats(body)

    assert body["total_records"] == 3
    assert len(body["business_rules"]) == 5
    rule_ids = [r["rule_id"] for r in body["business_rules"]]
    assert rule_ids == ["DQ-01", "DQ-02", "DQ-03", "DQ-04", "DQ-05"]
    assert all(r["status"] == "PASS" for r in body["business_rules"])
    assert len(body["by_source"]) == 2
    assert len(body["by_buyer"]) == 3


def test_extended_graph_node_types(v2_client: TestClient) -> None:
    g_buyer = v2_client.get("/api/v1/entities/ENT-BUYER-001/graph")
    assert g_buyer.status_code == 200
    bdata = g_buyer.json()
    _assert_no_v2_monetary_floats(bdata)
    node_types = {n["node_type"] for n in bdata["nodes"]}
    assert {"BUYER", "CONSORTIUM_UT", "SUPPLIER", "MUNICIPALITY", "UNSPSC_SECTOR"}.issubset(
        node_types
    )

    g_paco = v2_client.get("/api/v1/entities/ENT-SUP-003/graph")
    assert g_paco.status_code == 200
    pdata = g_paco.json()
    paco_nodes = [n for n in pdata["nodes"] if n["node_type"] == "PACO_SANCTION"]
    assert len(paco_nodes) == 1
    assert paco_nodes[0]["sanctioned"] is True
    assert paco_nodes[0]["risk_tier"] == "CRITICAL"
