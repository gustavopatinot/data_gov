"""Incremental Bronze connectors for SECOP (Socrata SODA API & local deterministic fixtures)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx

from data_engineering.ingestion.models import (
    DivipolaRecord,
    PacoSanctionRecord,
    SecopContractBronze,
    SourceDatasetLiteral,
    UnspscRecord,
    UtMemberBronze,
)

SODA_BASE_URL = "https://www.datos.gov.co/resource"
SODA_DATASET_IDS: dict[SourceDatasetLiteral, str] = {
    "secop_ii": "jbjy-vk9h",
    "secop_i": "f789-7hwg",
    "tvec": "2t2d-g232",
}

_MODALIDAD_MAP: dict[str, str] = {
    "licitacion publica": "Licitación Pública",
    "licitación pública": "Licitación Pública",
    "seleccion abreviada": "Selección Abreviada",
    "selección abreviada": "Selección Abreviada",
    "contratacion directa": "Contratación Directa",
    "contratación directa": "Contratación Directa",
    "minima cuantia": "Mínima Cuantía",
    "mínima cuantía": "Mínima Cuantía",
    "concurso de meritos": "Concurso de Méritos",
    "concurso de méritos": "Concurso de Méritos",
    "acuerdo marco de precios": "Acuerdo Marco de Precios",
}

_TIPO_CONTRATO_MAP: dict[str, str] = {
    "obra": "Obra",
    "prestacion de servicios": "Prestación de Servicios",
    "prestación de servicios": "Prestación de Servicios",
    "suministro": "Suministro",
    "consultoria": "Consultoría",
    "consultoría": "Consultoría",
    "compraventa": "Compraventa",
    "interventoria": "Interventoría",
    "interventoría": "Interventoría",
}

_ESTADO_CONTRATO_MAP: dict[str, str] = {
    "en ejecucion": "En Ejecución",
    "en ejecución": "En Ejecución",
    "liquidado": "Liquidado",
    "terminado": "Terminado",
    "suspendido": "Suspendido",
    "modificado": "Modificado",
}


@dataclass(slots=True)
class IngestionBatch:
    """Validated Bronze ingestion payload ready for Parquet persistence."""

    contracts: list[SecopContractBronze] = field(default_factory=list)
    ut_members: list[UtMemberBronze] = field(default_factory=list)
    divipola: list[DivipolaRecord] = field(default_factory=list)
    unspsc: list[UnspscRecord] = field(default_factory=list)
    paco_sanciones: list[PacoSanctionRecord] = field(default_factory=list)
    ingested_at_utc: str = field(
        default_factory=lambda: datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _to_exact_decimal_str(raw_value: Any, default: str = "0.00") -> str:
    """Convert raw SODA string/Decimal/int into a canonical DECIMAL(18,2) string without float."""
    if raw_value is None or str(raw_value).strip() == "":
        return default
    if isinstance(raw_value, float):
        raise ValueError("Float value encountered during SODA normalization; parse JSON floats as str.")
    cleaned = str(raw_value).strip().replace(",", "")
    dec = Decimal(cleaned).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{dec:.2f}"


def _extract_iso_date(raw_value: Any, fallback: str | None = None) -> str | None:
    """Normalize SODA ISO timestamps (YYYY-MM-DDTHH:MM:SS.sss) to YYYY-MM-DD."""
    if raw_value is None:
        return fallback
    text = str(raw_value).strip()
    if not text:
        return fallback
    return text[:10]


def _normalize_enum(raw_value: Any, mapping: dict[str, str], default: str) -> str:
    if raw_value is None:
        return default
    text = str(raw_value).strip()
    return mapping.get(text.lower(), text if text in mapping.values() else default)


class SocrataSecopConnector:
    """Incremental Socrata SODA API connector for datos.gov.co (SECOP II, SECOP I, TVEC)."""

    def __init__(
        self,
        source_dataset: SourceDatasetLiteral = "secop_ii",
        dataset_version: str = "2026.11-cut01",
        cutoff_date: date | None = None,
        app_token: str | None = None,
        base_url: str = SODA_BASE_URL,
        page_size: int = 1000,
        max_retries: int = 3,
        backoff_seconds: float = 0.5,
        timeout_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.source_dataset = source_dataset
        self.resource_id = SODA_DATASET_IDS[source_dataset]
        self.dataset_version = dataset_version
        self.cutoff_date = cutoff_date or date.today()
        self.app_token = app_token
        self.base_url = base_url.rstrip("/")
        self.page_size = page_size
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.timeout_seconds = timeout_seconds
        self._external_client = client

    def build_query_params(
        self,
        watermark_date: date | None = None,
        limit: int | None = None,
        offset: int = 0,
        date_column: str = "fecha_de_firma",
    ) -> dict[str, str]:
        """Build SoQL incremental query parameters with watermark and cutoff filtering."""
        clauses: list[str] = []
        if watermark_date is not None:
            clauses.append(f"{date_column} >= '{watermark_date.isoformat()}T00:00:00.000'")
        if self.cutoff_date is not None:
            clauses.append(f"{date_column} <= '{self.cutoff_date.isoformat()}T23:59:59.999'")

        params: dict[str, str] = {
            "$limit": str(limit or self.page_size),
            "$offset": str(offset),
            "$order": f"{date_column} ASC",
        }
        if clauses:
            params["$where"] = " AND ".join(clauses)
        return params

    def _request_page(self, client: httpx.Client, params: dict[str, str]) -> list[dict[str, Any]]:
        url = f"{self.base_url}/{self.resource_id}.json"
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.app_token:
            headers["X-App-Token"] = self.app_token

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = client.get(url, params=params, headers=headers)
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"Retryable SODA status {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                # Parse JSON numbers as str so floats never enter monetary normalization.
                payload = json.loads(response.text, parse_float=str)
                if not isinstance(payload, list):
                    raise ValueError(f"Expected list from SODA API, got {type(payload).__name__}")
                return payload
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt == self.max_retries:
                    break
                time.sleep(self.backoff_seconds * (2 ** (attempt - 1)))

        assert last_exc is not None
        raise last_exc

    def normalize_soda_record(self, raw: dict[str, Any]) -> SecopContractBronze:
        """Map raw SODA JSON payload into a strict Bronze contract model."""
        divipola_raw = str(raw.get("codigo_divipola") or raw.get("codigo_municipio") or "11001")
        divipola_digits = "".join(ch for ch in divipola_raw if ch.isdigit()).zfill(5)[:5]

        unspsc_raw = str(
            raw.get("codigo_unspsc") or raw.get("codigo_de_categoria_principal") or "72101500"
        )
        unspsc_digits = "".join(ch for ch in unspsc_raw if ch.isdigit()).zfill(8)[:8]

        fecha_firma = _extract_iso_date(
            raw.get("fecha_firma") or raw.get("fecha_de_firma"),
            fallback=self.cutoff_date.isoformat(),
        )
        assert fecha_firma is not None
        fecha_pub = _extract_iso_date(
            raw.get("fecha_publicacion") or raw.get("fecha_de_publicacion"),
            fallback=fecha_firma,
        )
        fecha_inicio = _extract_iso_date(
            raw.get("fecha_inicio") or raw.get("fecha_de_inicio_del_contrato"),
            fallback=fecha_firma,
        )
        fecha_fin = _extract_iso_date(
            raw.get("fecha_fin") or raw.get("fecha_de_fin_del_contrato"),
            fallback=fecha_inicio,
        )
        fecha_const = _extract_iso_date(raw.get("fecha_constitucion_contratista"), fallback=None)

        nombre_contratista = str(
            raw.get("nombre_contratista") or raw.get("proveedor_adjudicado") or "PROVEEDOR SIN NOMBRE"
        ).strip()
        es_consorcio = bool(
            raw.get("es_consorcio_ut")
            if "es_consorcio_ut" in raw
            else any(
                token in nombre_contratista.upper()
                for token in ("CONSORCIO", "UNION TEMPORAL", "UNIÓN TEMPORAL", "UT ")
            )
        )

        normalized: dict[str, Any] = {
            "id_contrato": str(raw.get("id_contrato") or raw.get("referencia_del_contrato")).strip(),
            "id_proceso": str(
                raw.get("id_proceso") or raw.get("proceso_de_compra") or raw.get("id_contrato")
            ).strip(),
            "source_dataset": self.source_dataset,
            "dataset_version": str(raw.get("dataset_version") or self.dataset_version),
            "cutoff_date": _extract_iso_date(raw.get("cutoff_date"), fallback=self.cutoff_date.isoformat()),
            "nit_entidad": str(raw.get("nit_entidad") or raw.get("nit_de_la_entidad")).strip(),
            "nombre_entidad": str(raw.get("nombre_entidad") or raw.get("nombre_de_la_entidad")).strip(),
            "codigo_divipola": divipola_digits,
            "nit_contratista": str(
                raw.get("nit_contratista") or raw.get("documento_proveedor")
            ).strip(),
            "nombre_contratista": nombre_contratista,
            "es_consorcio_ut": es_consorcio,
            "miembros_consorcio_ut": raw.get("miembros_consorcio_ut") or [],
            "codigo_unspsc": unspsc_digits,
            "modalidad_contratacion": _normalize_enum(
                raw.get("modalidad_contratacion") or raw.get("modalidad_de_contratacion"),
                _MODALIDAD_MAP,
                "Contratación Directa",
            ),
            "tipo_contrato": _normalize_enum(
                raw.get("tipo_contrato") or raw.get("tipo_de_contrato"),
                _TIPO_CONTRATO_MAP,
                "Prestación de Servicios",
            ),
            "estado_contrato": _normalize_enum(
                raw.get("estado_contrato") or raw.get("estado_del_contrato"),
                _ESTADO_CONTRATO_MAP,
                "En Ejecución",
            ),
            "objeto_contrato": str(
                raw.get("objeto_contrato")
                or raw.get("descripcion_del_proceso")
                or "Objeto contractual no especificado"
            ).strip(),
            "fecha_publicacion": fecha_pub,
            "fecha_firma": fecha_firma,
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "fecha_constitucion_contratista": fecha_const,
            "numero_oferentes": max(1, int(raw.get("numero_oferentes") or 1)),
            "valor_contrato": _to_exact_decimal_str(
                raw.get("valor_contrato") or raw.get("valor_del_contrato")
            ),
            "valor_adiciones": _to_exact_decimal_str(
                raw.get("valor_adiciones") or raw.get("valor_de_las_adiciones"),
                default="0.00",
            ),
            "valor_pagado": _to_exact_decimal_str(
                raw.get("valor_pagado") or raw.get("valor_pagado_del_contrato"),
                default="0.00",
            ),
            "presupuesto_oficial": _to_exact_decimal_str(
                raw.get("presupuesto_oficial")
                or raw.get("valor_contrato")
                or raw.get("valor_del_contrato"),
                default="0.00",
            ),
        }
        return SecopContractBronze.model_validate(normalized)

    def fetch_contracts(
        self,
        watermark_date: date | None = None,
        max_pages: int = 10,
    ) -> list[SecopContractBronze]:
        """Incrementally fetch and validate contracts from SODA API."""
        records: list[SecopContractBronze] = []
        owns_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=self.timeout_seconds)
        try:
            for page_idx in range(max_pages):
                params = self.build_query_params(
                    watermark_date=watermark_date,
                    limit=self.page_size,
                    offset=page_idx * self.page_size,
                )
                rows = self._request_page(client, params)
                if not rows:
                    break
                for row in rows:
                    records.append(self.normalize_soda_record(row))
                if len(rows) < self.page_size:
                    break
        finally:
            if owns_client:
                client.close()
        return records


class LocalFixtureConnector:
    """Deterministic Bronze connector loading and validating all local JSONL fixtures."""

    CONTRACT_FILES: tuple[str, ...] = (
        "secop_ii_sample.jsonl",
        "secop_i_sample.jsonl",
        "tvec_sample.jsonl",
    )
    DIVIPOLA_FILE = "divipola_sample.jsonl"
    UNSPSC_FILE = "unspsc_sample.jsonl"
    PACO_FILE = "paco_sanciones_sample.jsonl"

    def __init__(self, fixtures_dir: Path | str) -> None:
        self.fixtures_dir = Path(fixtures_dir)

    @staticmethod
    def _iter_jsonl(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
        if not path.exists():
            raise FileNotFoundError(f"Required fixture file not found: {path}")
        with path.open("r", encoding="utf-8") as handle:
            for lineno, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                yield lineno, json.loads(line)

    def load_contracts(
        self,
        watermark_date: date | None = None,
        cutoff_date: date | None = None,
    ) -> tuple[list[SecopContractBronze], list[UtMemberBronze]]:
        """Load and validate SECOP II, SECOP I, and TVEC fixtures + flattened UT members."""
        contracts: list[SecopContractBronze] = []
        ut_members: list[UtMemberBronze] = []

        for filename in self.CONTRACT_FILES:
            path = self.fixtures_dir / filename
            for lineno, payload in self._iter_jsonl(path):
                try:
                    model = SecopContractBronze.model_validate(payload)
                except Exception as exc:
                    raise ValueError(
                        f"Bronze contract validation failed at {path.name}:{lineno}: {exc}"
                    ) from exc

                if watermark_date is not None and model.fecha_firma < watermark_date:
                    continue
                if cutoff_date is not None and model.cutoff_date > cutoff_date:
                    continue

                contracts.append(model)
                ut_members.extend(model.extract_ut_members())

        return contracts, ut_members

    def load_divipola(self) -> list[DivipolaRecord]:
        """Load and validate DIVIPOLA geographic dimension fixtures."""
        path = self.fixtures_dir / self.DIVIPOLA_FILE
        return [DivipolaRecord.model_validate(row) for _, row in self._iter_jsonl(path)]

    def load_unspsc(self) -> list[UnspscRecord]:
        """Load and validate UNSPSC procurement catalog fixtures."""
        path = self.fixtures_dir / self.UNSPSC_FILE
        return [UnspscRecord.model_validate(row) for _, row in self._iter_jsonl(path)]

    def load_paco_sanciones(self) -> list[PacoSanctionRecord]:
        """Load and validate PACO/SIRI/DIAN sanction fixtures."""
        path = self.fixtures_dir / self.PACO_FILE
        return [PacoSanctionRecord.model_validate(row) for _, row in self._iter_jsonl(path)]

    def load_all(
        self,
        watermark_date: date | None = None,
        cutoff_date: date | None = None,
    ) -> IngestionBatch:
        """Load and strictly validate all Bronze fixture datasets into an IngestionBatch."""
        contracts, ut_members = self.load_contracts(
            watermark_date=watermark_date,
            cutoff_date=cutoff_date,
        )
        return IngestionBatch(
            contracts=contracts,
            ut_members=ut_members,
            divipola=self.load_divipola(),
            unspsc=self.load_unspsc(),
            paco_sanciones=self.load_paco_sanciones(),
        )
