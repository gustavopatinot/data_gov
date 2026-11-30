"""Contract & Governance verification suite (Phase 0 & Phase 1 Gate 1)."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import yaml

from scripts.check_governance import check_governance

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = REPO_ROOT / "contracts"
FIXTURES_DIR = REPO_ROOT / "fixtures"


def test_workspace_governance_rules_pass() -> None:
    violations = check_governance(REPO_ROOT)
    assert violations == [], f"Governance violations found: {violations}"


def test_all_bronze_fixtures_conform_to_json_schema() -> None:
    schema = json.loads((CONTRACTS_DIR / "secop_bronze.schema.json").read_text(encoding="utf-8"))
    contract_validator = jsonschema.Draft202012Validator(schema)

    total_rows = 0
    seen_ids: set[str] = set()
    leading_zero_divipola_found = False
    leading_zero_unspsc_found = False

    for fname in ("secop_ii_sample.jsonl", "secop_i_sample.jsonl", "tvec_sample.jsonl"):
        path = FIXTURES_DIR / fname
        assert path.exists(), f"Missing fixture file: {fname}"
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            row = json.loads(line)
            contract_validator.validate(row)
            assert row["id_contrato"] not in seen_ids, f"Duplicate id_contrato at {fname}:{lineno}"
            seen_ids.add(row["id_contrato"])
            if row["codigo_divipola"].startswith("0"):
                leading_zero_divipola_found = True
            if row["codigo_unspsc"].startswith("0"):
                leading_zero_unspsc_found = True
            # Verify monetary values are strings, NEVER float/int
            for field in ("valor_contrato", "valor_adiciones", "valor_pagado", "presupuesto_oficial"):
                assert isinstance(row[field], str), f"{field} must be exact decimal string"
            total_rows += 1

    assert total_rows >= 200
    assert leading_zero_divipola_found, "Fixtures must test leading-zero DIVIPOLA preservation (e.g. 05001)"
    assert leading_zero_unspsc_found, "Fixtures must test leading-zero UNSPSC preservation (e.g. 01010100)"


def test_reference_fixtures_conform_to_json_schema() -> None:
    schema = json.loads((CONTRACTS_DIR / "secop_bronze.schema.json").read_text(encoding="utf-8"))
    mapping = [
        ("divipola_sample.jsonl", "divipola_record"),
        ("unspsc_sample.jsonl", "unspsc_record"),
        ("paco_sanciones_sample.jsonl", "paco_sanction_record"),
    ]
    for fname, def_name in mapping:
        sub_schema = {
            "$schema": schema["$schema"],
            "$defs": schema["$defs"],
            "$ref": f"#/$defs/{def_name}",
        }
        validator = jsonschema.Draft202012Validator(sub_schema)
        lines = (FIXTURES_DIR / fname).read_text(encoding="utf-8").splitlines()
        assert len(lines) >= 2
        for line in lines:
            validator.validate(json.loads(line))


def test_openapi_and_gold_contracts_are_well_formed() -> None:
    openapi = yaml.safe_load((CONTRACTS_DIR / "api_v1.openapi.yaml").read_text(encoding="utf-8"))
    assert openapi["openapi"].startswith("3.1")
    for required_path in (
        "/health",
        "/api/v1/summary",
        "/api/v1/contracts",
        "/api/v1/contracts/{id_contrato}",
        "/api/v1/contracts/{id_contrato}/ocds",
        "/api/v1/ocds/package",
        "/api/v1/export/contracts",
        "/api/v1/entities",
        "/api/v1/entities/{entity_id}/graph",
        "/api/v1/buyers/{nit_entidad}",
        "/api/v1/suppliers/{entity_id}",
        "/api/v1/red-flags",
        "/api/v1/spending/explorer",
        "/api/v1/markets",
        "/api/v1/scores/good-procurement",
        "/api/v1/competency-questions",
        "/api/v1/competency-questions/{question_id}/run",
        "/api/v1/data-quality",
        "/api/v1/search/hybrid",
        "/api/v1/rag/query",
    ):
        assert required_path in openapi["paths"], f"Missing OpenAPI path: {required_path}"

    gold = json.loads((CONTRACTS_DIR / "gold_analytics.schema.json").read_text(encoding="utf-8"))
    expected_tables = {
        "gold_contracts",
        "gold_entity_summary",
        "gold_resolved_entities",
        "gold_ut_memberships",
        "gold_entity_graph_edges",
        "gold_red_flags",
        "gold_entity_risk_scores",
        "gold_market_concentration",
        "gold_procurement_scores",
        "gold_data_quality_metrics",
    }
    assert expected_tables.issubset(set(gold["tables"].keys()))
