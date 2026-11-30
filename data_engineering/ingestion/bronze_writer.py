"""Bronze Parquet writer using explicit PyArrow schemas with exact decimal128(18, 2) and string IDs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from data_engineering.ingestion.connectors import IngestionBatch
from data_engineering.ingestion.models import (
    DivipolaRecord,
    PacoSanctionRecord,
    SecopContractBronze,
    UnspscRecord,
    UtMemberBronze,
)

SECOP_CONTRACTS_BRONZE_SCHEMA = pa.schema(
    [
        pa.field("id_contrato", pa.string(), nullable=False),
        pa.field("id_proceso", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("dataset_version", pa.string(), nullable=False),
        pa.field("cutoff_date", pa.date32(), nullable=False),
        pa.field("nit_entidad", pa.string(), nullable=False),
        pa.field("nombre_entidad", pa.string(), nullable=False),
        pa.field("codigo_divipola", pa.string(), nullable=False),
        pa.field("nit_contratista", pa.string(), nullable=False),
        pa.field("nombre_contratista", pa.string(), nullable=False),
        pa.field("es_consorcio_ut", pa.bool_(), nullable=False),
        pa.field("codigo_unspsc", pa.string(), nullable=False),
        pa.field("modalidad_contratacion", pa.string(), nullable=False),
        pa.field("tipo_contrato", pa.string(), nullable=False),
        pa.field("estado_contrato", pa.string(), nullable=False),
        pa.field("objeto_contrato", pa.string(), nullable=False),
        pa.field("fecha_publicacion", pa.date32(), nullable=False),
        pa.field("fecha_firma", pa.date32(), nullable=False),
        pa.field("fecha_inicio", pa.date32(), nullable=False),
        pa.field("fecha_fin", pa.date32(), nullable=False),
        pa.field("fecha_constitucion_contratista", pa.date32(), nullable=True),
        pa.field("numero_oferentes", pa.int32(), nullable=False),
        pa.field("valor_contrato", pa.decimal128(18, 2), nullable=False),
        pa.field("valor_adiciones", pa.decimal128(18, 2), nullable=False),
        pa.field("valor_pagado", pa.decimal128(18, 2), nullable=False),
        pa.field("presupuesto_oficial", pa.decimal128(18, 2), nullable=False),
        pa.field("ingested_at_utc", pa.string(), nullable=False),
        pa.field("lineage_hash", pa.string(), nullable=False),
    ]
)

UT_MEMBERS_BRONZE_SCHEMA = pa.schema(
    [
        pa.field("id_contrato", pa.string(), nullable=False),
        pa.field("nit_contratista", pa.string(), nullable=False),
        pa.field("nombre_contratista", pa.string(), nullable=False),
        pa.field("nit_miembro", pa.string(), nullable=False),
        pa.field("nombre_miembro", pa.string(), nullable=False),
        pa.field("porcentaje_participacion", pa.decimal128(6, 2), nullable=False),
        pa.field("dataset_version", pa.string(), nullable=False),
        pa.field("cutoff_date", pa.date32(), nullable=False),
    ]
)

DIVIPOLA_BRONZE_SCHEMA = pa.schema(
    [
        pa.field("codigo_divipola", pa.string(), nullable=False),
        pa.field("codigo_departamento", pa.string(), nullable=False),
        pa.field("departamento", pa.string(), nullable=False),
        pa.field("municipio", pa.string(), nullable=False),
        pa.field("region", pa.string(), nullable=False),
    ]
)

UNSPSC_BRONZE_SCHEMA = pa.schema(
    [
        pa.field("codigo_unspsc", pa.string(), nullable=False),
        pa.field("codigo_segmento", pa.string(), nullable=False),
        pa.field("codigo_familia", pa.string(), nullable=False),
        pa.field("descripcion_unspsc", pa.string(), nullable=False),
        pa.field("sector", pa.string(), nullable=False),
    ]
)

PACO_SANCIONES_BRONZE_SCHEMA = pa.schema(
    [
        pa.field("id_sancion", pa.string(), nullable=False),
        pa.field("nit_sancionado", pa.string(), nullable=False),
        pa.field("nombre_sancionado", pa.string(), nullable=False),
        pa.field("fuente_sancion", pa.string(), nullable=False),
        pa.field("tipo_sancion", pa.string(), nullable=False),
        pa.field("fecha_inicio_sancion", pa.date32(), nullable=False),
        pa.field("fecha_fin_sancion", pa.date32(), nullable=False),
        pa.field("monto_sancion", pa.decimal128(18, 2), nullable=False),
        pa.field("vigente", pa.bool_(), nullable=False),
    ]
)


@dataclass(frozen=True, slots=True)
class BronzeArtifactReport:
    """Metadata describing a written Bronze Parquet file."""

    name: str
    path: str
    rows: int


class BronzeParquetWriter:
    """Writes strictly typed Bronze Parquet datasets to <data_dir>/bronze/."""

    def __init__(self, bronze_dir: Path | str) -> None:
        self.bronze_dir = Path(bronze_dir)
        self.bronze_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def contracts_to_table(
        contracts: list[SecopContractBronze],
        ingested_at_utc: str,
    ) -> pa.Table:
        columns = {
            "id_contrato": [c.id_contrato for c in contracts],
            "id_proceso": [c.id_proceso for c in contracts],
            "source_dataset": [c.source_dataset for c in contracts],
            "dataset_version": [c.dataset_version for c in contracts],
            "cutoff_date": [c.cutoff_date for c in contracts],
            "nit_entidad": [c.nit_entidad for c in contracts],
            "nombre_entidad": [c.nombre_entidad for c in contracts],
            "codigo_divipola": [c.codigo_divipola for c in contracts],
            "nit_contratista": [c.nit_contratista for c in contracts],
            "nombre_contratista": [c.nombre_contratista for c in contracts],
            "es_consorcio_ut": [c.es_consorcio_ut for c in contracts],
            "codigo_unspsc": [c.codigo_unspsc for c in contracts],
            "modalidad_contratacion": [c.modalidad_contratacion for c in contracts],
            "tipo_contrato": [c.tipo_contrato for c in contracts],
            "estado_contrato": [c.estado_contrato for c in contracts],
            "objeto_contrato": [c.objeto_contrato for c in contracts],
            "fecha_publicacion": [c.fecha_publicacion for c in contracts],
            "fecha_firma": [c.fecha_firma for c in contracts],
            "fecha_inicio": [c.fecha_inicio for c in contracts],
            "fecha_fin": [c.fecha_fin for c in contracts],
            "fecha_constitucion_contratista": [
                c.fecha_constitucion_contratista for c in contracts
            ],
            "numero_oferentes": [c.numero_oferentes for c in contracts],
            "valor_contrato": [c.valor_contrato for c in contracts],
            "valor_adiciones": [c.valor_adiciones for c in contracts],
            "valor_pagado": [c.valor_pagado for c in contracts],
            "presupuesto_oficial": [c.presupuesto_oficial for c in contracts],
            "ingested_at_utc": [ingested_at_utc for _ in contracts],
            "lineage_hash": [c.lineage_hash() for c in contracts],
        }
        return pa.table(columns, schema=SECOP_CONTRACTS_BRONZE_SCHEMA)

    @staticmethod
    def ut_members_to_table(members: list[UtMemberBronze]) -> pa.Table:
        columns = {
            "id_contrato": [m.id_contrato for m in members],
            "nit_contratista": [m.nit_contratista for m in members],
            "nombre_contratista": [m.nombre_contratista for m in members],
            "nit_miembro": [m.nit_miembro for m in members],
            "nombre_miembro": [m.nombre_miembro for m in members],
            "porcentaje_participacion": [m.porcentaje_participacion for m in members],
            "dataset_version": [m.dataset_version for m in members],
            "cutoff_date": [m.cutoff_date for m in members],
        }
        return pa.table(columns, schema=UT_MEMBERS_BRONZE_SCHEMA)

    @staticmethod
    def divipola_to_table(records: list[DivipolaRecord]) -> pa.Table:
        columns = {
            "codigo_divipola": [r.codigo_divipola for r in records],
            "codigo_departamento": [r.codigo_departamento for r in records],
            "departamento": [r.departamento for r in records],
            "municipio": [r.municipio for r in records],
            "region": [r.region for r in records],
        }
        return pa.table(columns, schema=DIVIPOLA_BRONZE_SCHEMA)

    @staticmethod
    def unspsc_to_table(records: list[UnspscRecord]) -> pa.Table:
        columns = {
            "codigo_unspsc": [r.codigo_unspsc for r in records],
            "codigo_segmento": [r.codigo_segmento for r in records],
            "codigo_familia": [r.codigo_familia for r in records],
            "descripcion_unspsc": [r.descripcion_unspsc for r in records],
            "sector": [r.sector for r in records],
        }
        return pa.table(columns, schema=UNSPSC_BRONZE_SCHEMA)

    @staticmethod
    def paco_sanciones_to_table(records: list[PacoSanctionRecord]) -> pa.Table:
        columns = {
            "id_sancion": [r.id_sancion for r in records],
            "nit_sancionado": [r.nit_sancionado for r in records],
            "nombre_sancionado": [r.nombre_sancionado for r in records],
            "fuente_sancion": [r.fuente_sancion for r in records],
            "tipo_sancion": [r.tipo_sancion for r in records],
            "fecha_inicio_sancion": [r.fecha_inicio_sancion for r in records],
            "fecha_fin_sancion": [r.fecha_fin_sancion for r in records],
            "monto_sancion": [r.monto_sancion for r in records],
            "vigente": [r.vigente for r in records],
        }
        return pa.table(columns, schema=PACO_SANCIONES_BRONZE_SCHEMA)

    def _write_table(self, name: str, table: pa.Table) -> BronzeArtifactReport:
        out_path = self.bronze_dir / f"{name}.parquet"
        pq.write_table(table, out_path, compression="snappy")
        return BronzeArtifactReport(name=name, path=str(out_path), rows=table.num_rows)

    def write_batch(self, batch: IngestionBatch) -> dict[str, BronzeArtifactReport]:
        """Persist all 5 Bronze Parquet tables with explicit PyArrow schemas."""
        reports = [
            self._write_table(
                "secop_contracts_bronze",
                self.contracts_to_table(batch.contracts, batch.ingested_at_utc),
            ),
            self._write_table(
                "ut_members_bronze",
                self.ut_members_to_table(batch.ut_members),
            ),
            self._write_table(
                "divipola_bronze",
                self.divipola_to_table(batch.divipola),
            ),
            self._write_table(
                "unspsc_bronze",
                self.unspsc_to_table(batch.unspsc),
            ),
            self._write_table(
                "paco_sanciones_bronze",
                self.paco_sanciones_to_table(batch.paco_sanciones),
            ),
        ]
        return {report.name: report for report in reports}
