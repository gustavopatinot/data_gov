"""Strict Pydantic v2 Bronze contracts for SECOP Intelligence.

Enforces workspace governance rules:
- Rule 1: Exact Decimal arithmetic (DECIMAL(18,2)); float inputs are strictly rejected.
- Rule 2: All domain identifiers preserved as strict strings (no int coercion, preserving leading zeros).
- Rule 6: Deterministic SHA-256 lineage hashing for traceability.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

DECIMAL_QUANT = Decimal("0.01")
MAX_DECIMAL_18_2 = Decimal("9999999999999999.99")
MIN_DECIMAL_18_2 = Decimal("-9999999999999999.99")

DIVIPOLA_PATTERN = re.compile(r"^\d{5}$")
DEPT_PATTERN = re.compile(r"^\d{2}$")
UNSPSC_PATTERN = re.compile(r"^\d{8}$")
SEGMENT_PATTERN = re.compile(r"^\d{2}$")
FAMILY_PATTERN = re.compile(r"^\d{4}$")


def _validate_strict_decimal(value: Any) -> Decimal:
    """Parse exact monetary Decimal(18,2); strictly reject floats and booleans."""
    if isinstance(value, bool):
        raise ValueError("Boolean values are prohibited for monetary Decimal fields.")
    if isinstance(value, float):
        raise ValueError(
            "Float inputs are strictly prohibited for monetary fields (Rule 1). "
            "Pass a decimal.Decimal or exact decimal string."
        )
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Monetary decimal string cannot be empty.")
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal amount string: {value!r}") from exc
    elif isinstance(value, int):
        dec = Decimal(value)
    else:
        raise ValueError(
            f"Unsupported type {type(value).__name__} for monetary Decimal field; "
            "expected Decimal or str."
        )

    if not dec.is_finite():
        raise ValueError(f"Monetary Decimal must be finite, got {value!r}")

    quantized = dec.quantize(DECIMAL_QUANT, rounding=ROUND_HALF_UP)
    if quantized > MAX_DECIMAL_18_2 or quantized < MIN_DECIMAL_18_2:
        raise ValueError(f"Monetary Decimal exceeds DECIMAL(18,2) bounds: {quantized}")
    return quantized


def _validate_strict_percentage(value: Any) -> Decimal:
    """Parse exact percentage Decimal(6,2) in [0.00, 100.00]; strictly reject floats."""
    dec = _validate_strict_decimal(value)
    if dec < Decimal("0.00") or dec > Decimal("100.00"):
        raise ValueError(f"Percentage must be between 0.00 and 100.00, got {dec}")
    return dec


def _validate_strict_string(value: Any) -> str:
    """Require strict str without numeric coercion so leading zeros are never lost."""
    if not isinstance(value, str):
        raise ValueError(
            f"Identifier must be a string preserving leading zeros (Rule 2), got {type(value).__name__}."
        )
    return value


StrictMonetaryDecimal = Annotated[Decimal, BeforeValidator(_validate_strict_decimal)]
StrictPercentageDecimal = Annotated[Decimal, BeforeValidator(_validate_strict_percentage)]
StrictIdentifierStr = Annotated[str, BeforeValidator(_validate_strict_string)]

SourceDatasetLiteral = Literal["secop_ii", "secop_i", "tvec"]
ModalidadLiteral = Literal[
    "Licitación Pública",
    "Selección Abreviada",
    "Contratación Directa",
    "Mínima Cuantía",
    "Concurso de Méritos",
    "Acuerdo Marco de Precios",
]
TipoContratoLiteral = Literal[
    "Obra",
    "Prestación de Servicios",
    "Suministro",
    "Consultoría",
    "Compraventa",
    "Interventoría",
]
EstadoContratoLiteral = Literal[
    "En Ejecución",
    "Liquidado",
    "Terminado",
    "Suspendido",
    "Modificado",
]
FuenteSancionLiteral = Literal["PACO", "SIRI", "DIAN", "CONTRALORIA"]


def compute_lineage_hash(*parts: Any) -> str:
    """Compute a deterministic lowercase SHA-256 hex digest over canonical string representations."""
    canonical_parts: list[str] = []
    for part in parts:
        if part is None:
            canonical_parts.append("")
        elif isinstance(part, Decimal):
            canonical_parts.append(f"{part.quantize(DECIMAL_QUANT, rounding=ROUND_HALF_UP):.2f}")
        elif isinstance(part, date):
            canonical_parts.append(part.isoformat())
        else:
            canonical_parts.append(str(part).strip())
    payload = "|".join(canonical_parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class UtMemberInput(BaseModel):
    """Nested consortium / Unión Temporal member matching contracts/secop_bronze.schema.json."""

    model_config = ConfigDict(extra="forbid")

    nit_miembro: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_miembro: StrictIdentifierStr = Field(min_length=2)
    porcentaje_participacion: StrictPercentageDecimal


class UtMemberBronze(BaseModel):
    """Flattened consortium/UT membership row written to ut_members_bronze.parquet."""

    model_config = ConfigDict(extra="forbid")

    id_contrato: StrictIdentifierStr = Field(min_length=4, max_length=64)
    nit_contratista: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_contratista: StrictIdentifierStr = Field(min_length=2)
    nit_miembro: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_miembro: StrictIdentifierStr = Field(min_length=2)
    porcentaje_participacion: StrictPercentageDecimal
    dataset_version: StrictIdentifierStr = Field(min_length=4, max_length=32)
    cutoff_date: date


class SecopContractBronze(BaseModel):
    """Strict Bronze contract model aligned 1:1 with contracts/secop_bronze.schema.json."""

    model_config = ConfigDict(extra="forbid")

    id_contrato: StrictIdentifierStr = Field(min_length=4, max_length=64)
    id_proceso: StrictIdentifierStr = Field(min_length=4, max_length=64)
    source_dataset: SourceDatasetLiteral
    dataset_version: StrictIdentifierStr = Field(min_length=4, max_length=32)
    cutoff_date: date
    nit_entidad: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_entidad: StrictIdentifierStr = Field(min_length=3)
    codigo_divipola: StrictIdentifierStr
    nit_contratista: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_contratista: StrictIdentifierStr = Field(min_length=2)
    es_consorcio_ut: bool
    miembros_consorcio_ut: list[UtMemberInput] = Field(default_factory=list)
    codigo_unspsc: StrictIdentifierStr
    modalidad_contratacion: ModalidadLiteral
    tipo_contrato: TipoContratoLiteral
    estado_contrato: EstadoContratoLiteral
    objeto_contrato: StrictIdentifierStr = Field(min_length=10)
    fecha_publicacion: date
    fecha_firma: date
    fecha_inicio: date
    fecha_fin: date
    fecha_constitucion_contratista: date | None = None
    numero_oferentes: int = Field(ge=1)
    valor_contrato: StrictMonetaryDecimal
    valor_adiciones: StrictMonetaryDecimal
    valor_pagado: StrictMonetaryDecimal
    presupuesto_oficial: StrictMonetaryDecimal

    @field_validator("codigo_divipola")
    @classmethod
    def _check_divipola(cls, value: str) -> str:
        if not DIVIPOLA_PATTERN.match(value):
            raise ValueError(
                f"codigo_divipola must be exactly 5 digits preserving leading zeros, got {value!r}"
            )
        return value

    @field_validator("codigo_unspsc")
    @classmethod
    def _check_unspsc(cls, value: str) -> str:
        if not UNSPSC_PATTERN.match(value):
            raise ValueError(
                f"codigo_unspsc must be exactly 8 digits preserving leading zeros, got {value!r}"
            )
        return value

    @field_validator("numero_oferentes", mode="before")
    @classmethod
    def _reject_bool_oferentes(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("numero_oferentes must be an integer >= 1, not bool.")
        return value

    def extract_ut_members(self) -> list[UtMemberBronze]:
        """Flatten nested consortium/UT members into Bronze rows."""
        return [
            UtMemberBronze(
                id_contrato=self.id_contrato,
                nit_contratista=self.nit_contratista,
                nombre_contratista=self.nombre_contratista,
                nit_miembro=member.nit_miembro,
                nombre_miembro=member.nombre_miembro,
                porcentaje_participacion=member.porcentaje_participacion,
                dataset_version=self.dataset_version,
                cutoff_date=self.cutoff_date,
            )
            for member in self.miembros_consorcio_ut
        ]

    def lineage_hash(self) -> str:
        """Return deterministic SHA-256 lineage hash over immutable Bronze key fields."""
        return compute_lineage_hash(
            self.id_contrato,
            self.source_dataset,
            self.dataset_version,
            self.cutoff_date,
            self.nit_entidad,
            self.nit_contratista,
            self.valor_contrato,
            self.valor_adiciones,
            self.valor_pagado,
            self.presupuesto_oficial,
        )


class DivipolaRecord(BaseModel):
    """Strict Bronze DIVIPOLA geographic dimension record."""

    model_config = ConfigDict(extra="forbid")

    codigo_divipola: StrictIdentifierStr
    codigo_departamento: StrictIdentifierStr
    departamento: StrictIdentifierStr = Field(min_length=2)
    municipio: StrictIdentifierStr = Field(min_length=2)
    region: StrictIdentifierStr = Field(min_length=2)

    @field_validator("codigo_divipola")
    @classmethod
    def _check_divipola(cls, value: str) -> str:
        if not DIVIPOLA_PATTERN.match(value):
            raise ValueError(f"codigo_divipola must be exactly 5 digits, got {value!r}")
        return value

    @field_validator("codigo_departamento")
    @classmethod
    def _check_depto(cls, value: str) -> str:
        if not DEPT_PATTERN.match(value):
            raise ValueError(f"codigo_departamento must be exactly 2 digits, got {value!r}")
        return value


class UnspscRecord(BaseModel):
    """Strict Bronze UNSPSC procurement catalog record."""

    model_config = ConfigDict(extra="forbid")

    codigo_unspsc: StrictIdentifierStr
    codigo_segmento: StrictIdentifierStr
    codigo_familia: StrictIdentifierStr
    descripcion_unspsc: StrictIdentifierStr = Field(min_length=3)
    sector: StrictIdentifierStr = Field(min_length=2)

    @field_validator("codigo_unspsc")
    @classmethod
    def _check_unspsc(cls, value: str) -> str:
        if not UNSPSC_PATTERN.match(value):
            raise ValueError(f"codigo_unspsc must be exactly 8 digits, got {value!r}")
        return value

    @field_validator("codigo_segmento")
    @classmethod
    def _check_segmento(cls, value: str) -> str:
        if not SEGMENT_PATTERN.match(value):
            raise ValueError(f"codigo_segmento must be exactly 2 digits, got {value!r}")
        return value

    @field_validator("codigo_familia")
    @classmethod
    def _check_familia(cls, value: str) -> str:
        if not FAMILY_PATTERN.match(value):
            raise ValueError(f"codigo_familia must be exactly 4 digits, got {value!r}")
        return value


class PacoSanctionRecord(BaseModel):
    """Strict Bronze PACO / SIRI / DIAN / Contraloría sanction record."""

    model_config = ConfigDict(extra="forbid")

    id_sancion: StrictIdentifierStr = Field(min_length=4)
    nit_sancionado: StrictIdentifierStr = Field(min_length=5, max_length=24)
    nombre_sancionado: StrictIdentifierStr = Field(min_length=2)
    fuente_sancion: FuenteSancionLiteral
    tipo_sancion: StrictIdentifierStr = Field(min_length=3)
    fecha_inicio_sancion: date
    fecha_fin_sancion: date
    monto_sancion: StrictMonetaryDecimal
    vigente: bool
