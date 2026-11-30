"""Modular asset graph definitions and freshness SLA checks for SECOP DE orchestration.

Designed to work cleanly with zero dependency on the `dagster` package while exposing
an optional Dagster bridge if Dagster is installed in a production orchestrator image.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class AssetDefinition:
    """Declarative metadata for a SECOP Data Engineering pipeline asset."""

    name: str
    layer: str
    owner: str
    deps: tuple[str, ...] = ()
    freshness_sla_hours: int = 24
    relative_artifact_path: str | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class AssetFreshnessStatus:
    """Freshness evaluation result for a single artifact on disk."""

    asset_name: str
    artifact_path: str
    exists: bool
    age_hours: float | None
    sla_hours: int
    within_sla: bool


@dataclass(frozen=True, slots=True)
class FreshnessReport:
    """Aggregated freshness SLA report across all materialized DE artifacts."""

    checked_at_utc: str
    all_fresh: bool
    assets: list[AssetFreshnessStatus] = field(default_factory=list)


SECOP_ASSET_GRAPH: tuple[AssetDefinition, ...] = (
    AssetDefinition(
        name="bronze_secop_contracts",
        layer="bronze",
        owner="data_engineering",
        freshness_sla_hours=24,
        relative_artifact_path="bronze/secop_contracts_bronze.parquet",
        description="Unified SECOP II, SECOP I, and TVEC Bronze Parquet with decimal128(18,2).",
    ),
    AssetDefinition(
        name="bronze_ut_members",
        layer="bronze",
        owner="data_engineering",
        deps=("bronze_secop_contracts",),
        freshness_sla_hours=24,
        relative_artifact_path="bronze/ut_members_bronze.parquet",
        description="Flattened consortium/UT membership Bronze Parquet.",
    ),
    AssetDefinition(
        name="bronze_divipola",
        layer="bronze",
        owner="data_engineering",
        freshness_sla_hours=168,
        relative_artifact_path="bronze/divipola_bronze.parquet",
        description="DANE DIVIPOLA geographic dimension preserving 5-digit leading-zero codes.",
    ),
    AssetDefinition(
        name="bronze_unspsc",
        layer="bronze",
        owner="data_engineering",
        freshness_sla_hours=168,
        relative_artifact_path="bronze/unspsc_bronze.parquet",
        description="UNSPSC procurement catalog preserving 8-digit leading-zero codes.",
    ),
    AssetDefinition(
        name="bronze_paco_sanciones",
        layer="bronze",
        owner="data_engineering",
        freshness_sla_hours=24,
        relative_artifact_path="bronze/paco_sanciones_bronze.parquet",
        description="PACO/SIRI/DIAN/Contraloría sanctions registry Bronze Parquet.",
    ),
    AssetDefinition(
        name="stg_secop_contracts",
        layer="staging",
        owner="data_engineering",
        deps=("bronze_secop_contracts",),
        freshness_sla_hours=24,
        description="Deduplicated staging view with normalized NITs and DECIMAL(18,2) casts.",
    ),
    AssetDefinition(
        name="stg_ut_members",
        layer="staging",
        owner="data_engineering",
        deps=("bronze_ut_members",),
        freshness_sla_hours=24,
        relative_artifact_path="secop.duckdb",
        description="Materialized DuckDB table of UT/Consortium members for Data Science.",
    ),
    AssetDefinition(
        name="silver_ocds_contracts",
        layer="silver",
        owner="data_engineering",
        deps=("stg_secop_contracts", "bronze_divipola", "bronze_unspsc", "bronze_paco_sanciones"),
        freshness_sla_hours=24,
        relative_artifact_path="secop.duckdb",
        description="OCDS 1.1 normalized Silver contracts with DIVIPOLA, UNSPSC, and PACO flags.",
    ),
    AssetDefinition(
        name="gold_contracts",
        layer="gold",
        owner="data_engineering",
        deps=("silver_ocds_contracts",),
        freshness_sla_hours=24,
        relative_artifact_path="gold/gold_contracts.parquet",
        description="Contract-first Gold analytical contracts table & Parquet export.",
    ),
    AssetDefinition(
        name="gold_entity_summary",
        layer="gold",
        owner="data_engineering",
        deps=("gold_contracts",),
        freshness_sla_hours=24,
        relative_artifact_path="gold/gold_entity_summary.parquet",
        description="Gold entity procurement summary aggregated by nit_entidad_norm.",
    ),
)


def topological_asset_order(
    assets: tuple[AssetDefinition, ...] = SECOP_ASSET_GRAPH,
) -> list[str]:
    """Return a deterministic topological execution order and validate DAG acyclicity."""
    by_name = {asset.name: asset for asset in assets}
    in_degree: dict[str, int] = {asset.name: 0 for asset in assets}
    dependents: dict[str, list[str]] = {asset.name: [] for asset in assets}

    for asset in assets:
        for dep in asset.deps:
            if dep not in by_name:
                raise ValueError(f"Asset '{asset.name}' depends on unknown asset '{dep}'.")
            in_degree[asset.name] += 1
            dependents[dep].append(asset.name)

    queue = deque(sorted(name for name, deg in in_degree.items() if deg == 0))
    order: list[str] = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for nxt in sorted(dependents[current]):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(assets):
        raise ValueError("Cycle detected in SECOP_ASSET_GRAPH.")
    return order


def check_asset_freshness(
    data_dir: Path | str,
    *,
    reference_time_utc: datetime | None = None,
    assets: tuple[AssetDefinition, ...] = SECOP_ASSET_GRAPH,
) -> FreshnessReport:
    """Evaluate file existence and modification age against each asset's freshness SLA."""
    base_dir = Path(data_dir).resolve()
    now = reference_time_utc or datetime.now(tz=UTC)
    statuses: list[AssetFreshnessStatus] = []

    for asset in assets:
        if asset.relative_artifact_path is None:
            continue
        artifact = base_dir / asset.relative_artifact_path
        if not artifact.exists():
            statuses.append(
                AssetFreshnessStatus(
                    asset_name=asset.name,
                    artifact_path=str(artifact),
                    exists=False,
                    age_hours=None,
                    sla_hours=asset.freshness_sla_hours,
                    within_sla=False,
                )
            )
            continue

        mtime = datetime.fromtimestamp(artifact.stat().st_mtime, tz=UTC)
        age_hours = max(0.0, (now - mtime).total_seconds() / 3600.0)
        statuses.append(
            AssetFreshnessStatus(
                asset_name=asset.name,
                artifact_path=str(artifact),
                exists=True,
                age_hours=round(age_hours, 4),
                sla_hours=asset.freshness_sla_hours,
                within_sla=age_hours <= asset.freshness_sla_hours,
            )
        )

    return FreshnessReport(
        checked_at_utc=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        all_fresh=all(item.within_sla for item in statuses),
        assets=statuses,
    )


def get_asset_catalog_metadata() -> list[dict[str, Any]]:
    """Serialize the asset graph into JSON-friendly dictionaries for observability/UI."""
    return [
        {
            "name": asset.name,
            "layer": asset.layer,
            "owner": asset.owner,
            "deps": list(asset.deps),
            "freshness_sla_hours": asset.freshness_sla_hours,
            "relative_artifact_path": asset.relative_artifact_path,
            "description": asset.description,
        }
        for asset in SECOP_ASSET_GRAPH
    ]
