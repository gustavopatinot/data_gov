"""Bronze ingestion models, connectors, and PyArrow Parquet writers."""

from __future__ import annotations

from data_engineering.ingestion.bronze_writer import (
    DIVIPOLA_BRONZE_SCHEMA,
    PACO_SANCIONES_BRONZE_SCHEMA,
    SECOP_CONTRACTS_BRONZE_SCHEMA,
    UNSPSC_BRONZE_SCHEMA,
    UT_MEMBERS_BRONZE_SCHEMA,
    BronzeParquetWriter,
)
from data_engineering.ingestion.connectors import (
    IngestionBatch,
    LocalFixtureConnector,
    SocrataSecopConnector,
)
from data_engineering.ingestion.models import (
    DivipolaRecord,
    PacoSanctionRecord,
    SecopContractBronze,
    UnspscRecord,
    UtMemberBronze,
    UtMemberInput,
    compute_lineage_hash,
)

__all__ = [
    "BronzeParquetWriter",
    "DIVIPOLA_BRONZE_SCHEMA",
    "DivipolaRecord",
    "IngestionBatch",
    "LocalFixtureConnector",
    "PACO_SANCIONES_BRONZE_SCHEMA",
    "PacoSanctionRecord",
    "SECOP_CONTRACTS_BRONZE_SCHEMA",
    "SecopContractBronze",
    "SocrataSecopConnector",
    "UNSPSC_BRONZE_SCHEMA",
    "UT_MEMBERS_BRONZE_SCHEMA",
    "UnspscRecord",
    "UtMemberBronze",
    "UtMemberInput",
    "compute_lineage_hash",
]
