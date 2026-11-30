"""Unit tests for strict Pydantic Bronze models, SODA/Local connectors, and PyArrow Bronze writer."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from data_engineering.ingestion.bronze_writer import BronzeParquetWriter
from data_engineering.ingestion.connectors import LocalFixtureConnector, SocrataSecopConnector
from data_engineering.ingestion.models import (
    DivipolaRecord,
    PacoSanctionRecord,
    SecopContractBronze,
    UnspscRecord,
    UtMemberInput,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"


def _sample_contract_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id_contrato": "CO1.PCCNTR.2026.99999",
        "id_proceso": "PROC.SECOP_II.2026.99999",
        "source_dataset": "secop_ii",
        "dataset_version": "2026.11-cut01",
        "cutoff_date": "2026-11-15",
        "nit_entidad": "890.905.211-1",
        "nombre_entidad": "Alcaldía de Medellín",
        "codigo_divipola": "05001",
        "nit_contratista": "00900412881",
        "nombre_contratista": "CONSTRUCTORA ANDINA S.A.S.",
        "es_consorcio_ut": False,
        "miembros_consorcio_ut": [],
        "codigo_unspsc": "01010100",
        "modalidad_contratacion": "Licitación Pública",
        "tipo_contrato": "Obra",
        "estado_contrato": "En Ejecución",
        "objeto_contrato": "Construcción y mejoramiento de vía terciaria rural en Medellín",
        "fecha_publicacion": "2026-02-01",
        "fecha_firma": "2026-02-20",
        "fecha_inicio": "2026-02-25",
        "fecha_fin": "2026-08-25",
        "fecha_constitucion_contratista": "2012-05-10",
        "numero_oferentes": 4,
        "valor_contrato": "125000000.50",
        "valor_adiciones": "12500000.25",
        "valor_pagado": "60000000.00",
        "presupuesto_oficial": "130000000.00",
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    "field",
    ["valor_contrato", "valor_adiciones", "valor_pagado", "presupuesto_oficial"],
)
def test_secop_contract_strictly_rejects_float_monetary_inputs(field: str) -> None:
    payload = _sample_contract_payload(**{field: 125000000.5})
    with pytest.raises(ValidationError, match="Float inputs are strictly prohibited"):
        SecopContractBronze.model_validate(payload)


def test_paco_and_ut_member_strictly_reject_floats_and_booleans() -> None:
    with pytest.raises(ValidationError, match="Float inputs are strictly prohibited"):
        UtMemberInput.model_validate(
            {
                "nit_miembro": "900412881-5",
                "nombre_miembro": "CONSTRUCTORA ANDINA S.A.S.",
                "porcentaje_participacion": 60.0,
            }
        )

    with pytest.raises(ValidationError, match="Float inputs are strictly prohibited"):
        PacoSanctionRecord.model_validate(
            {
                "id_sancion": "PACO-2026-00001",
                "nit_sancionado": "901412996-7",
                "nombre_sancionado": "INFRAESTRUCTURA EXPRESS",
                "fuente_sancion": "PACO",
                "tipo_sancion": "Inhabilidad",
                "fecha_inicio_sancion": "2026-01-01",
                "fecha_fin_sancion": "2028-01-01",
                "monto_sancion": 420000000.0,
                "vigente": True,
            }
        )

    with pytest.raises(ValidationError, match="Boolean values are prohibited"):
        SecopContractBronze.model_validate(_sample_contract_payload(valor_contrato=True))


def test_decimal_exact_quantization_and_leading_zeros() -> None:
    model = SecopContractBronze.model_validate(
        _sample_contract_payload(
            valor_contrato="100.005",
            codigo_divipola="05001",
            codigo_unspsc="01010100",
        )
    )
    assert isinstance(model.valor_contrato, Decimal)
    assert model.valor_contrato == Decimal("100.01")
    assert model.codigo_divipola == "05001"
    assert model.codigo_unspsc == "01010100"
    assert model.nit_contratista == "00900412881"

    # Integer coercion must be rejected so leading zeros are never stripped
    with pytest.raises(ValidationError, match="must be a string preserving leading zeros"):
        SecopContractBronze.model_validate(_sample_contract_payload(codigo_divipola=5001))

    with pytest.raises(ValidationError, match="must be exactly 5 digits"):
        DivipolaRecord.model_validate(
            {
                "codigo_divipola": "5001",
                "codigo_departamento": "05",
                "departamento": "Antioquia",
                "municipio": "Medellín",
                "region": "Andina",
            }
        )

    with pytest.raises(ValidationError, match="must be exactly 8 digits"):
        UnspscRecord.model_validate(
            {
                "codigo_unspsc": "1010100",
                "codigo_segmento": "01",
                "codigo_familia": "0101",
                "descripcion_unspsc": "Insumos agropecuarios",
                "sector": "Agropecuario",
            }
        )


def test_lineage_hash_is_deterministic() -> None:
    m1 = SecopContractBronze.model_validate(_sample_contract_payload())
    m2 = SecopContractBronze.model_validate(_sample_contract_payload())
    m3 = SecopContractBronze.model_validate(_sample_contract_payload(valor_contrato="125000000.51"))

    h1 = m1.lineage_hash()
    assert len(h1) == 64
    assert h1 == m2.lineage_hash()
    assert h1 != m3.lineage_hash()


def test_socrata_connector_watermark_retries_and_normalization() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        assert "fecha_de_firma >= '2026-01-01T00:00:00.000'" in str(request.url.params.get("$where"))
        if attempts["count"] == 1:
            return httpx.Response(429, text="Rate limit")
        raw_payload = [
            {
                "id_contrato": "CO1.PCCNTR.2026.SODA01",
                "proceso_de_compra": "PROC.SODA.01",
                "nit_de_la_entidad": "890.905.211-1",
                "nombre_de_la_entidad": "Alcaldía de Medellín",
                "codigo_municipio": "5001",
                "documento_proveedor": "00900412881",
                "proveedor_adjudicado": "CONSTRUCTORA ANDINA S.A.S.",
                "codigo_de_categoria_principal": "1010100",
                "modalidad_de_contratacion": "Licitación Pública",
                "tipo_de_contrato": "Obra",
                "estado_del_contrato": "En Ejecución",
                "descripcion_del_proceso": "Obra de pavimentación rural con recursos del municipio",
                "fecha_de_publicacion": "2026-01-10T00:00:00.000",
                "fecha_de_firma": "2026-01-25T00:00:00.000",
                "fecha_de_inicio_del_contrato": "2026-02-01T00:00:00.000",
                "fecha_de_fin_del_contrato": "2026-07-01T00:00:00.000",
                "valor_del_contrato": 95000000.75,
                "valor_de_las_adiciones": "5000000.25",
                "valor_pagado_del_contrato": "40000000.00",
            }
        ]
        return httpx.Response(200, text=json.dumps(raw_payload))

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        connector = SocrataSecopConnector(
            source_dataset="secop_ii",
            cutoff_date=date(2026, 11, 15),
            max_retries=3,
            backoff_seconds=0.0,
            client=client,
        )
        contracts = connector.fetch_contracts(watermark_date=date(2026, 1, 1), max_pages=1)

    assert attempts["count"] == 2
    assert len(contracts) == 1
    c = contracts[0]
    assert c.codigo_divipola == "05001"
    assert c.codigo_unspsc == "01010100"
    assert c.valor_contrato == Decimal("95000000.75")
    assert c.valor_adiciones == Decimal("5000000.25")


def test_local_fixture_connector_and_bronze_parquet_writer(tmp_path: Path) -> None:
    connector = LocalFixtureConnector(FIXTURES_DIR)
    batch = connector.load_all()

    assert len(batch.contracts) == 220
    assert len(batch.ut_members) > 0
    assert len(batch.divipola) == 8
    assert len(batch.unspsc) == 6
    assert len(batch.paco_sanciones) == 2

    bronze_dir = tmp_path / "bronze"
    writer = BronzeParquetWriter(bronze_dir)
    reports = writer.write_batch(batch)

    assert set(reports.keys()) == {
        "secop_contracts_bronze",
        "ut_members_bronze",
        "divipola_bronze",
        "unspsc_bronze",
        "paco_sanciones_bronze",
    }

    # Verify explicit PyArrow decimal128(18, 2) and string schemas on disk
    contracts_tbl = pq.read_table(bronze_dir / "secop_contracts_bronze.parquet")
    assert contracts_tbl.num_rows == 220
    for mcol in ("valor_contrato", "valor_adiciones", "valor_pagado", "presupuesto_oficial"):
        assert contracts_tbl.schema.field(mcol).type == pa.decimal128(18, 2)
    for scol in (
        "id_contrato",
        "id_proceso",
        "nit_entidad",
        "nit_contratista",
        "codigo_divipola",
        "codigo_unspsc",
    ):
        assert contracts_tbl.schema.field(scol).type == pa.string()

    divipola_vals = set(contracts_tbl.column("codigo_divipola").to_pylist())
    unspsc_vals = set(contracts_tbl.column("codigo_unspsc").to_pylist())
    assert "05001" in divipola_vals
    assert "01010100" in unspsc_vals

    ut_tbl = pq.read_table(bronze_dir / "ut_members_bronze.parquet")
    assert ut_tbl.schema.field("porcentaje_participacion").type == pa.decimal128(6, 2)

    paco_tbl = pq.read_table(bronze_dir / "paco_sanciones_bronze.parquet")
    assert paco_tbl.schema.field("monto_sancion").type == pa.decimal128(18, 2)
