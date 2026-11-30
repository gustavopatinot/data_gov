"""Contract integration tests for the SECOP Intelligence FastAPI backend.

Builds a self-contained, contract-compliant Gold DuckDB in ``tmp_path`` matching
``contracts/gold_analytics.schema.json`` and validates all 9 endpoints in
``contracts/api_v1.openapi.yaml`` including:
  - Zero-float monetary JSON serialization (strict ``^-?\\d+\\.\\d{2}$`` strings)
  - Leading-zero preservation for DIVIPOLA (``05001``) and UNSPSC (``01010100``)
  - Read-only DuckDB access & degraded health behavior
  - X-Request-ID and X-Process-Time-Ms tracing headers
  - 404 handling for missing contracts and entities
  - Hybrid search & grounded forensic RAG + safe refusal
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from fastapi.testclient import TestClient

from software.backend.app.config import Settings
from software.backend.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
DECIMAL_STR_RE = re.compile(r"^-?\d+\.\d{2}$")

MONETARY_FIELD_NAMES = {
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
    "valor_participacion_cop",
    "porcentaje_participacion",
    "total_valor_cop",
    "metric_value",
    "threshold_value",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _assert_no_monetary_floats(payload: Any, path: str = "$") -> None:
    """Recursively verify every monetary/decimal field is an exact 2-decimal string, never float/int."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            child_path = f"{path}.{key}"
            if key in MONETARY_FIELD_NAMES:
                assert isinstance(value, str), (
                    f"Monetary field {child_path} must be str, got {type(value).__name__}: {value!r}"
                )
                assert DECIMAL_STR_RE.match(value), (
                    f"Monetary field {child_path} does not match DECIMAL(18,2) pattern: {value!r}"
                )
            else:
                _assert_no_monetary_floats(value, child_path)
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            _assert_no_monetary_floats(item, f"{path}[{idx}]")


def _seed_contract_gold_db(db_path: Path) -> None:
    """Create all 7 Gold tables matching contracts/gold_analytics.schema.json."""
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE gold_contracts (
                id_contrato VARCHAR PRIMARY KEY,
                ocid VARCHAR,
                id_proceso VARCHAR,
                source_dataset VARCHAR,
                dataset_version VARCHAR,
                cutoff_date DATE,
                nit_entidad_raw VARCHAR,
                nit_entidad_norm VARCHAR,
                nombre_entidad VARCHAR,
                codigo_divipola VARCHAR,
                departamento VARCHAR,
                municipio VARCHAR,
                region VARCHAR,
                nit_contratista_raw VARCHAR,
                nit_contratista_norm VARCHAR,
                nombre_contratista VARCHAR,
                es_consorcio_ut BOOLEAN,
                codigo_unspsc VARCHAR,
                codigo_familia_unspsc VARCHAR,
                descripcion_unspsc VARCHAR,
                sector VARCHAR,
                modalidad_contratacion VARCHAR,
                tipo_contrato VARCHAR,
                estado_contrato VARCHAR,
                objeto_contrato VARCHAR,
                fecha_publicacion DATE,
                fecha_firma DATE,
                fecha_inicio DATE,
                fecha_fin DATE,
                fecha_constitucion_contratista DATE,
                dias_publicacion INTEGER,
                numero_oferentes INTEGER,
                valor_contrato DECIMAL(18,2),
                valor_adiciones DECIMAL(18,2),
                valor_total DECIMAL(18,2),
                valor_pagado DECIMAL(18,2),
                presupuesto_oficial DECIMAL(18,2),
                ratio_adiciones_pct DECIMAL(10,2),
                tiene_sancion_paco BOOLEAN,
                lineage_hash VARCHAR
            );

            CREATE TABLE gold_entity_summary (
                nit_entidad_norm VARCHAR PRIMARY KEY,
                nombre_entidad VARCHAR,
                codigo_divipola VARCHAR,
                departamento VARCHAR,
                municipio VARCHAR,
                total_contratos BIGINT,
                valor_total_contratado DECIMAL(18,2),
                valor_total_adiciones DECIMAL(18,2),
                contratos_directos BIGINT,
                pct_contratacion_directa DECIMAL(10,2),
                dataset_version VARCHAR,
                cutoff_date DATE
            );

            CREATE TABLE gold_resolved_entities (
                entity_id VARCHAR PRIMARY KEY,
                nit_canonical VARCHAR,
                dv_valido BOOLEAN,
                canonical_name VARCHAR,
                entity_type VARCHAR,
                aliases_json VARCHAR,
                raw_nits_json VARCHAR,
                total_contratos INTEGER,
                valor_total_cop DECIMAL(18,2),
                tiene_sancion_paco BOOLEAN,
                cluster_confidence DECIMAL(5,4),
                dataset_version VARCHAR,
                cutoff_date DATE,
                lineage_hash VARCHAR
            );

            CREATE TABLE gold_ut_memberships (
                id_contrato VARCHAR,
                consortium_entity_id VARCHAR,
                consortium_name VARCHAR,
                member_entity_id VARCHAR,
                member_nit_canonical VARCHAR,
                member_name VARCHAR,
                porcentaje_participacion DECIMAL(6,2),
                valor_participacion_cop DECIMAL(18,2),
                dataset_version VARCHAR,
                cutoff_date DATE
            );

            CREATE TABLE gold_entity_graph_edges (
                edge_id VARCHAR PRIMARY KEY,
                source_id VARCHAR,
                source_label VARCHAR,
                source_type VARCHAR,
                target_id VARCHAR,
                target_label VARCHAR,
                target_type VARCHAR,
                relation_type VARCHAR,
                weight_count INTEGER,
                total_valor_cop DECIMAL(18,2),
                sample_contract_id VARCHAR
            );

            CREATE TABLE gold_red_flags (
                flag_id VARCHAR PRIMARY KEY,
                id_contrato VARCHAR,
                entity_id_contratista VARCHAR,
                nit_entidad_norm VARCHAR,
                rule_id VARCHAR,
                rule_name VARCHAR,
                legal_basis VARCHAR,
                severity VARCHAR,
                risk_points INTEGER,
                metric_value DECIMAL(18,2),
                threshold_value DECIMAL(18,2),
                explanation VARCHAR,
                rule_sql_hash VARCHAR,
                dataset_version VARCHAR,
                cutoff_date DATE,
                lineage_hash VARCHAR
            );

            CREATE TABLE gold_entity_risk_scores (
                entity_id VARCHAR PRIMARY KEY,
                canonical_name VARCHAR,
                entity_type VARCHAR,
                total_flags INTEGER,
                critical_flags INTEGER,
                high_flags INTEGER,
                medium_flags INTEGER,
                risk_score INTEGER,
                risk_tier VARCHAR,
                valor_en_riesgo_cop DECIMAL(18,2),
                dataset_version VARCHAR,
                cutoff_date DATE
            );
            """
        )

        # Insert 3 Gold contracts covering leading-zero DIVIPOLA (05001, 08001),
        # leading-zero UNSPSC (01010100), Consortium/UT, Red Flags, and clean baseline.
        conn.execute(
            """
            INSERT INTO gold_contracts VALUES
            (
                'CO1.PCCNTR.2026.00191', 'ocds-col-CO1.PCCNTR.2026.00191', 'PROC.2026.00191',
                'secop_ii', '2026.11-cut01', DATE '2026-11-15',
                '890.905.211-1', '890905211-1', 'Alcaldía de Medellín',
                '05001', 'Antioquia', 'Medellín', 'Eje Cafetero - Antioquia',
                '901.700.111-1', '901700111-1', 'CONSORCIO VIAL ANTIOQUIA 2025',
                TRUE, '72101500', '7210', 'Servicios de construcción de malla vial',
                'Infraestructura', 'Licitación Pública', 'Obra', 'En Ejecución',
                'Rehabilitación de malla vial arterial en Medellín con sobrecosto por adiciones mayores al 50%',
                DATE '2026-01-10', DATE '2026-01-25', DATE '2026-02-01', DATE '2026-09-01',
                DATE '2025-01-10', 15, 2,
                CAST('450000000.00' AS DECIMAL(18,2)),
                CAST('270000000.00' AS DECIMAL(18,2)),
                CAST('720000000.00' AS DECIMAL(18,2)),
                CAST('500000000.00' AS DECIMAL(18,2)),
                CAST('460000000.00' AS DECIMAL(18,2)),
                CAST('60.00' AS DECIMAL(10,2)),
                FALSE, ?
            ),
            (
                'CO1.PCCNTR.2026.00210', 'ocds-col-CO1.PCCNTR.2026.00210', 'PROC.2026.00210',
                'secop_ii', '2026.11-cut01', DATE '2026-11-15',
                '890.480.184-4', '890480184-4', 'Alcaldía de Cartagena',
                '13001', 'Bolívar', 'Cartagena de Indias', 'Caribe',
                '900.999.888-2', '900999888-2', 'INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.',
                FALSE, '01010100', '0101', 'Insumos agropecuarios y semillas rurales',
                'Agropecuario', 'Contratación Directa', 'Suministro', 'En Ejecución',
                'Suministro de insumos agropecuarios rurales en Cartagena adjudicado a contratista con sanción PACO',
                DATE '2026-03-01', DATE '2026-03-03', DATE '2026-03-05', DATE '2026-07-05',
                DATE '2024-06-01', 2, 1,
                CAST('180000000.50' AS DECIMAL(18,2)),
                CAST('0.00' AS DECIMAL(18,2)),
                CAST('180000000.50' AS DECIMAL(18,2)),
                CAST('90000000.25' AS DECIMAL(18,2)),
                CAST('185000000.00' AS DECIMAL(18,2)),
                CAST('0.00' AS DECIMAL(10,2)),
                TRUE, ?
            ),
            (
                'CO1.PCCNTR.2026.00010', 'ocds-col-CO1.PCCNTR.2026.00010', 'PROC.2026.00010',
                'tvec', '2026.11-cut01', DATE '2026-11-15',
                '890.102.018-1', '890102018-1', 'Alcaldía de Barranquilla',
                '08001', 'Atlántico', 'Barranquilla', 'Caribe',
                '900.412.881-5', '900412881-5', 'CONSTRUCTORA ANDINA S.A.S.',
                FALSE, '43211500', '4321', 'Equipos de cómputo institucional',
                'Tecnología', 'Acuerdo Marco de Precios', 'Suministro', 'Liquidado',
                'Adquisición de estaciones de trabajo en Barranquilla por Tienda Virtual',
                DATE '2026-02-01', DATE '2026-02-18', DATE '2026-02-20', DATE '2026-05-20',
                DATE '2016-05-01', 17, 5,
                CAST('95000000.00' AS DECIMAL(18,2)),
                CAST('5000000.00' AS DECIMAL(18,2)),
                CAST('100000000.00' AS DECIMAL(18,2)),
                CAST('100000000.00' AS DECIMAL(18,2)),
                CAST('100000000.00' AS DECIMAL(18,2)),
                CAST('5.26' AS DECIMAL(10,2)),
                FALSE, ?
            )
            """,
            [
                _sha256("CO1.PCCNTR.2026.00191|2026.11-cut01"),
                _sha256("CO1.PCCNTR.2026.00210|2026.11-cut01"),
                _sha256("CO1.PCCNTR.2026.00010|2026.11-cut01"),
            ],
        )

        conn.execute(
            """
            INSERT INTO gold_entity_summary VALUES
            ('890905211-1', 'Alcaldía de Medellín', '05001', 'Antioquia', 'Medellín', 1, 720000000.00, 270000000.00, 0, 0.00, '2026.11-cut01', DATE '2026-11-15'),
            ('890480184-4', 'Alcaldía de Cartagena', '13001', 'Bolívar', 'Cartagena de Indias', 1, 180000000.50, 0.00, 1, 100.00, '2026.11-cut01', DATE '2026-11-15'),
            ('890102018-1', 'Alcaldía de Barranquilla', '08001', 'Atlántico', 'Barranquilla', 1, 100000000.00, 5000000.00, 0, 0.00, '2026.11-cut01', DATE '2026-11-15')
            """
        )

        conn.execute(
            """
            INSERT INTO gold_resolved_entities VALUES
            ('ENT-BUYER-001', '890905211-1', TRUE, 'Alcaldía de Medellín', 'BUYER',
             ?, ?, 1, 720000000.00, FALSE, 0.9950, '2026.11-cut01', DATE '2026-11-15', ?),
            ('ENT-UT-001', '901700111-1', TRUE, 'CONSORCIO VIAL ANTIOQUIA 2025', 'CONSORTIUM_UT',
             ?, ?, 1, 720000000.00, FALSE, 0.9800, '2026.11-cut01', DATE '2026-11-15', ?),
            ('ENT-SUP-001', '900412881-5', TRUE, 'CONSTRUCTORA ANDINA S.A.S.', 'SUPPLIER',
             ?, ?, 2, 532000000.00, FALSE, 0.9910, '2026.11-cut01', DATE '2026-11-15', ?),
            ('ENT-SUP-002', '901290774-3', TRUE, 'OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.', 'SUPPLIER',
             ?, ?, 1, 288000000.00, FALSE, 0.9850, '2026.11-cut01', DATE '2026-11-15', ?),
            ('ENT-SUP-003', '900999888-2', TRUE, 'INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.', 'SUPPLIER',
             ?, ?, 1, 180000000.50, TRUE, 0.9990, '2026.11-cut01', DATE '2026-11-15', ?)
            """,
            [
                json.dumps(["ALCALDIA DE MEDELLIN"]),
                json.dumps(["890.905.211-1"]),
                _sha256("ENT-BUYER-001"),
                json.dumps(["Consorcio Vial Antioquia 2025"]),
                json.dumps(["901.700.111-1"]),
                _sha256("ENT-UT-001"),
                json.dumps(["CONSTRUCTORA ANDINA SAS", "Constructora Andina S.A.S."]),
                json.dumps(["900.412.881-5", "9004128815"]),
                _sha256("ENT-SUP-001"),
                json.dumps(["Obras y Pavimentos del Pacífico SAS"]),
                json.dumps(["901290774-3"]),
                _sha256("ENT-SUP-002"),
                json.dumps(["Infraestructura Express del Caribe"]),
                json.dumps(["900.999.888-2"]),
                _sha256("ENT-SUP-003"),
            ],
        )

        conn.execute(
            """
            INSERT INTO gold_ut_memberships VALUES
            ('CO1.PCCNTR.2026.00191', 'ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025',
             'ENT-SUP-001', '900412881-5', 'CONSTRUCTORA ANDINA S.A.S.',
             60.00, 432000000.00, '2026.11-cut01', DATE '2026-11-15'),
            ('CO1.PCCNTR.2026.00191', 'ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025',
             'ENT-SUP-002', '901290774-3', 'OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.',
             40.00, 288000000.00, '2026.11-cut01', DATE '2026-11-15')
            """
        )

        conn.execute(
            """
            INSERT INTO gold_entity_graph_edges VALUES
            ('EDGE-001', 'ENT-BUYER-001', 'Alcaldía de Medellín', 'BUYER',
             'ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025', 'CONSORTIUM_UT',
             'AWARDED_TO', 1, 720000000.00, 'CO1.PCCNTR.2026.00191'),
            ('EDGE-002', 'ENT-SUP-001', 'CONSTRUCTORA ANDINA S.A.S.', 'SUPPLIER',
             'ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025', 'CONSORTIUM_UT',
             'MEMBER_OF', 1, 432000000.00, 'CO1.PCCNTR.2026.00191'),
            ('EDGE-003', 'ENT-SUP-002', 'OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.', 'SUPPLIER',
             'ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025', 'CONSORTIUM_UT',
             'MEMBER_OF', 1, 288000000.00, 'CO1.PCCNTR.2026.00191')
            """
        )

        conn.execute(
            """
            INSERT INTO gold_red_flags VALUES
            (
                'RF-001-CO1.PCCNTR.2026.00191', 'CO1.PCCNTR.2026.00191',
                'ENT-UT-001', '890905211-1',
                'RF-001', 'Sobrecosto por adiciones > 50%',
                'Ley 80 de 1993, Art. 40 Parágrafo',
                'CRITICAL', 40, 60.00, 50.00,
                'Adiciones por COP 270000000.00 representan el 60.00% del valor inicial (umbral legal 50.00%).',
                ?, '2026.11-cut01', DATE '2026-11-15', ?
            ),
            (
                'RF-004-CO1.PCCNTR.2026.00210', 'CO1.PCCNTR.2026.00210',
                'ENT-SUP-003', '890480184-4',
                'RF-004', 'Contratista con sanción PACO vigente',
                'Ley 80 de 1993 Art. 8 / Estatuto Anticorrupción Ley 1474 de 2011',
                'CRITICAL', 50, 1.00, 0.00,
                'El contratista INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S. registra inhabilidad vigente en PACO.',
                ?, '2026.11-cut01', DATE '2026-11-15', ?
            )
            """,
            [
                _sha256("SELECT * FROM gold_contracts WHERE ratio_adiciones_pct > 50.00"),
                _sha256("RF-001|CO1.PCCNTR.2026.00191"),
                _sha256("SELECT * FROM gold_contracts WHERE tiene_sancion_paco = TRUE"),
                _sha256("RF-004|CO1.PCCNTR.2026.00210"),
            ],
        )

        conn.execute(
            """
            INSERT INTO gold_entity_risk_scores VALUES
            ('ENT-UT-001', 'CONSORCIO VIAL ANTIOQUIA 2025', 'CONSORTIUM_UT', 1, 1, 0, 0, 82, 'CRITICAL', 720000000.00, '2026.11-cut01', DATE '2026-11-15'),
            ('ENT-SUP-003', 'INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.', 'SUPPLIER', 1, 1, 0, 0, 95, 'CRITICAL', 180000000.50, '2026.11-cut01', DATE '2026-11-15'),
            ('ENT-SUP-001', 'CONSTRUCTORA ANDINA S.A.S.', 'SUPPLIER', 0, 0, 0, 0, 20, 'LOW', 0.00, '2026.11-cut01', DATE '2026-11-15'),
            ('ENT-SUP-002', 'OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.', 'SUPPLIER', 0, 0, 0, 0, 18, 'LOW', 0.00, '2026.11-cut01', DATE '2026-11-15'),
            ('ENT-BUYER-001', 'Alcaldía de Medellín', 'BUYER', 1, 1, 0, 0, 55, 'HIGH', 720000000.00, '2026.11-cut01', DATE '2026-11-15')
            """
        )
    finally:
        conn.close()


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "secop_gold_test.duckdb"
    _seed_contract_gold_db(db_path)
    app = create_app(Settings(db_path=db_path, data_dir=tmp_path))
    return TestClient(app)


def test_openapi_paths_match_contract(client: TestClient) -> None:
    contract = yaml.safe_load((REPO_ROOT / "contracts/api_v1.openapi.yaml").read_text(encoding="utf-8"))
    generated = client.app.openapi()
    for path, methods in contract["paths"].items():
        assert path in generated["paths"], f"Missing route {path} in FastAPI OpenAPI schema"
        for method in methods:
            assert method in generated["paths"][path], f"Missing {method.upper()} {path}"


def test_health_and_tracing_headers(client: TestClient) -> None:
    resp = client.get("/health", headers={"X-Request-ID": "trace-test-123"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "trace-test-123"
    assert float(resp.headers["X-Process-Time-Ms"]) >= 0.0

    data = resp.json()
    assert data == {
        "status": "ok",
        "db_connected": True,
        "dataset_version": "2026.11-cut01",
        "cutoff_date": "2026-11-15",
        "gold_contracts_count": 3,
        "red_flags_count": 2,
    }


def test_health_degraded_when_db_missing(tmp_path: Path) -> None:
    missing_db = tmp_path / "nonexistent.duckdb"
    degraded_client = TestClient(create_app(Settings(db_path=missing_db, data_dir=tmp_path)))
    resp = degraded_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["db_connected"] is False


def test_executive_summary_exact_decimals(client: TestClient) -> None:
    resp = client.get("/api/v1/summary")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)

    assert body["dataset_version"] == "2026.11-cut01"
    assert body["cutoff_date"] == "2026-11-15"
    assert body["total_contracts"] == 3
    assert body["total_value_cop"] == "1000000000.50"
    assert body["total_additions_cop"] == "275000000.00"
    assert body["total_entities_resolved"] == 5
    assert body["total_red_flags"] == 2
    assert body["contracts_with_flags"] == 2
    assert body["value_at_risk_cop"] == "900000000.50"

    prefixes = {row["departamento"]: row["codigo_divipola_prefix"] for row in body["by_department"]}
    assert prefixes["Antioquia"] == "05"
    assert prefixes["Atlántico"] == "08"


def test_contracts_list_filters_and_leading_zeros(client: TestClient) -> None:
    resp = client.get("/api/v1/contracts")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)
    assert body["total"] == 3

    by_id = {c["id_contrato"]: c for c in body["items"]}
    assert by_id["CO1.PCCNTR.2026.00191"]["codigo_divipola"] == "05001"
    assert by_id["CO1.PCCNTR.2026.00010"]["codigo_divipola"] == "08001"
    assert by_id["CO1.PCCNTR.2026.00210"]["codigo_unspsc"] == "01010100"

    # Filter by exact leading-zero DIVIPOLA and decimal range
    filtered = client.get(
        "/api/v1/contracts",
        params={"codigo_divipola": "05001", "min_valor": "500000000.00", "risk_tier": "CRITICAL"},
    )
    assert filtered.status_code == 200
    fdata = filtered.json()
    assert fdata["total"] == 1
    assert fdata["items"][0]["id_contrato"] == "CO1.PCCNTR.2026.00191"


def test_contract_detail_with_ut_members_red_flags_and_404(client: TestClient) -> None:
    resp = client.get("/api/v1/contracts/CO1.PCCNTR.2026.00191")
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)
    assert body["es_consorcio_ut"] is True
    assert body["ratio_adiciones_pct"] == "60.00"
    assert len(body["red_flags"]) == 1
    assert body["red_flags"][0]["rule_id"] == "RF-001"
    assert len(body["ut_members"]) == 2
    assert body["ut_members"][0]["porcentaje_participacion"] == "60.00"
    assert body["ut_members"][1]["porcentaje_participacion"] == "40.00"

    not_found = client.get("/api/v1/contracts/CO1.DOES.NOT.EXIST")
    assert not_found.status_code == 404


def test_entities_list_and_graph_and_404(client: TestClient) -> None:
    resp = client.get("/api/v1/entities", params={"risk_tier": "CRITICAL"})
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)
    assert body["total"] == 2
    assert all(item["risk_tier"] == "CRITICAL" for item in body["items"])

    # Query entity graph for Buyer -> expands 2-hop to Consortium UT and its 2 members
    graph_resp = client.get("/api/v1/entities/ENT-BUYER-001/graph")
    assert graph_resp.status_code == 200
    gdata = graph_resp.json()
    _assert_no_monetary_floats(gdata)
    assert gdata["center_entity_id"] == "ENT-BUYER-001"
    node_ids = {n["id"] for n in gdata["nodes"]}
    assert {"ENT-BUYER-001", "ENT-UT-001", "ENT-SUP-001", "ENT-SUP-002"}.issubset(node_ids)
    assert len(gdata["edges"]) == 3

    missing = client.get("/api/v1/entities/ENT-UNKNOWN-999/graph")
    assert missing.status_code == 404


def test_red_flags_list_filtering(client: TestClient) -> None:
    resp = client.get("/api/v1/red-flags", params={"rule_id": "RF-004", "severity": "CRITICAL"})
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)
    assert body["total"] == 1
    flag = body["items"][0]
    assert flag["id_contrato"] == "CO1.PCCNTR.2026.00210"
    assert flag["valor_total"] == "180000000.50"
    assert len(flag["rule_sql_hash"]) == 64


def test_hybrid_search_endpoint(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/search/hybrid",
        json={
            "query": "malla vial Medellín adiciones",
            "departamento": "Antioquia",
            "only_flagged": True,
            "top_k": 5,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    _assert_no_monetary_floats(body)
    assert body["total_candidates"] == 1
    assert len(body["hits"]) == 1
    assert body["hits"][0]["id_contrato"] == "CO1.PCCNTR.2026.00191"
    assert body["hits"][0]["valor_total"] == "720000000.00"


def test_rag_grounded_and_safe_refusal(client: TestClient) -> None:
    # Grounded forensic query
    grounded = client.post(
        "/api/v1/rag/query",
        json={
            "question": "¿Qué contratos de malla vial en Medellín tienen sobrecosto por adiciones?",
            "departamento": "Antioquia",
            "only_flagged": True,
            "top_k": 3,
        },
    )
    assert grounded.status_code == 200
    gbody = grounded.json()
    _assert_no_monetary_floats(gbody)
    assert gbody["grounded"] is True
    assert gbody["refusal_reason"] is None
    assert len(gbody["citations"]) >= 1
    assert gbody["citations"][0]["id_contrato"] == "CO1.PCCNTR.2026.00191"
    assert "CO1.PCCNTR.2026.00191" in gbody["answer"]
    assert "720000000.00" in gbody["answer"]

    # Out-of-domain query must trigger safe refusal with zero hallucinated citations
    refusal = client.post(
        "/api/v1/rag/query",
        json={
            "question": "¿Qué contratos de cohetes espaciales orbitales firmó la Gobernación de Marte?",
            "top_k": 3,
        },
    )
    assert refusal.status_code == 200
    rbody = refusal.json()
    assert rbody["grounded"] is False
    assert rbody["refusal_reason"]
    assert rbody["citations"] == []
