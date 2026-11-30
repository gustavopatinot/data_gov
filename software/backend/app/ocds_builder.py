"""OCDS 1.1 Release Package builder for SECOP Intelligence (Modo Colombia).

Produces valid Open Contracting Data Standard (OCDS) 1.1 JSON release packages
covering all 5 contracting stages (planning, tender, award, contract, implementation)
with exact DECIMAL(18,2) string amounts in COP (never floats), disaggregated
Consortium/UT party roles, UNSPSC item classifications, and SECOP lineage extensions.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from software.backend.app.schemas import (
    ContractDetail,
    OcdsPublisher,
    OcdsReleasePackage,
)

OCDS_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
OCDS_PUBLISHER_NAME = "SECOP Intelligence Colombia (Modo Colombia)"
OCDS_PUBLISHER_SCHEME = "CO-SECOP-OCDS"


def _to_iso_timestamp(date_str: str, fallback: str = "2026-01-01") -> str:
    clean = (date_str or "").strip() or fallback
    if "T" in clean:
        return clean
    return f"{clean}T00:00:00Z"


def _map_procurement_method(modalidad: str) -> str:
    norm = (modalidad or "").lower()
    if "directa" in norm or "régimen especial" in norm or "regimen especial" in norm:
        return "direct"
    if "licitación" in norm or "licitacion" in norm or "subasta" in norm or "concurso" in norm:
        return "open"
    if "abreviada" in norm or "mínima" in norm or "minima" in norm or "acuerdo marco" in norm:
        return "selective"
    return "limited"


def _map_contract_status(estado: str) -> str:
    norm = (estado or "").lower()
    if "liquidado" in norm or "terminado" in norm or "cerrado" in norm:
        return "terminated"
    if "cancelado" in norm or "anulado" in norm:
        return "cancelled"
    if "pendiente" in norm or "borrador" in norm:
        return "pending"
    return "active"


def build_ocds_release(detail: ContractDetail) -> dict[str, Any]:
    """Build a single OCDS 1.1 5-stage release object from a Gold ContractDetail."""
    buyer_party_id = f"CO-NIT-{detail.nit_entidad_norm}"
    supplier_party_id = f"CO-NIT-{detail.nit_contratista_norm}"
    award_id = f"AWD-{detail.id_contrato}"

    parties: list[dict[str, Any]] = [
        {
            "id": buyer_party_id,
            "name": detail.nombre_entidad,
            "identifier": {
                "scheme": "CO-DIAN-NIT",
                "id": detail.nit_entidad_norm,
                "legalName": detail.nombre_entidad,
            },
            "address": {
                "region": detail.departamento,
                "locality": detail.municipio,
                "postalCode": detail.codigo_divipola,
                "countryName": "Colombia",
            },
            "roles": ["buyer"],
        },
        {
            "id": supplier_party_id,
            "name": detail.nombre_contratista,
            "identifier": {
                "scheme": "CO-DIAN-NIT",
                "id": detail.nit_contratista_norm,
                "legalName": detail.nombre_contratista,
            },
            "roles": ["supplier"],
            "details": {
                "isConsortiumUT": detail.es_consorcio_ut,
                "pacoSanctioned": detail.tiene_sancion_paco,
            },
        },
    ]

    for member in detail.ut_members:
        parties.append(
            {
                "id": member.member_entity_id,
                "name": member.member_name,
                "identifier": {
                    "scheme": "CO-DIAN-NIT",
                    "id": member.member_nit_canonical,
                    "legalName": member.member_name,
                },
                "roles": ["supplier", "consortiumMember"],
                "details": {
                    "consortiumPartyId": supplier_party_id,
                    "participationPercentage": member.porcentaje_participacion,
                    "participationValueCop": member.valor_participacion_cop,
                },
            }
        )

    amendments: list[dict[str, Any]] = []
    if Decimal(detail.valor_adiciones) > Decimal("0.00"):
        amendments.append(
            {
                "id": f"AMD-{detail.id_contrato}-01",
                "date": _to_iso_timestamp(detail.cutoff_date, fallback=detail.fecha_firma),
                "rationale": (
                    f"Adición presupuestal acumulada equivalente al {detail.ratio_adiciones_pct}% "
                    "del valor inicial del contrato."
                ),
                "description": f"Adiciones acumuladas por COP {detail.valor_adiciones}",
                "amount": {
                    "amount": detail.valor_adiciones,
                    "currency": "COP",
                },
                "ratioAdditionsPct": detail.ratio_adiciones_pct,
            }
        )

    contract_obj: dict[str, Any] = {
        "id": detail.id_contrato,
        "awardID": award_id,
        "title": detail.objeto_contrato,
        "status": _map_contract_status(detail.estado_contrato),
        "period": {
            "startDate": _to_iso_timestamp(detail.fecha_inicio, fallback=detail.fecha_firma),
            "endDate": _to_iso_timestamp(detail.fecha_fin, fallback=detail.fecha_firma),
        },
        "dateSigned": _to_iso_timestamp(detail.fecha_firma, fallback=detail.cutoff_date),
        "value": {
            "amount": detail.valor_total,
            "currency": "COP",
        },
        "amendments": amendments,
        "implementation": {
            "transactions": [
                {
                    "id": f"TX-{detail.id_contrato}",
                    "source": detail.source_dataset,
                    "date": _to_iso_timestamp(detail.cutoff_date, fallback=detail.fecha_firma),
                    "value": {
                        "amount": detail.valor_pagado,
                        "currency": "COP",
                    },
                    "payer": {"id": buyer_party_id, "name": detail.nombre_entidad},
                    "payee": {"id": supplier_party_id, "name": detail.nombre_contratista},
                }
            ]
        },
    }

    return {
        "ocid": detail.ocid,
        "id": f"{detail.id_contrato}-{detail.dataset_version}",
        "date": _to_iso_timestamp(detail.fecha_firma, fallback=detail.cutoff_date),
        "tag": ["planning", "tender", "award", "contract", "implementation"],
        "initiationType": "tender",
        "language": "es",
        "buyer": {
            "id": buyer_party_id,
            "name": detail.nombre_entidad,
        },
        "parties": parties,
        "planning": {
            "budget": {
                "id": detail.id_proceso,
                "description": f"Presupuesto oficial del proceso {detail.id_proceso}",
                "amount": {
                    "amount": detail.presupuesto_oficial,
                    "currency": "COP",
                },
            }
        },
        "tender": {
            "id": detail.id_proceso,
            "title": detail.objeto_contrato,
            "status": "complete",
            "procurementMethod": _map_procurement_method(detail.modalidad_contratacion),
            "procurementMethodDetails": detail.modalidad_contratacion,
            "numberOfTenderers": detail.numero_oferentes,
            "tenderPeriod": {
                "startDate": _to_iso_timestamp(
                    detail.fecha_publicacion, fallback=detail.fecha_firma
                ),
                "endDate": _to_iso_timestamp(detail.fecha_firma, fallback=detail.cutoff_date),
                "durationInDays": detail.dias_publicacion,
            },
            "value": {
                "amount": detail.presupuesto_oficial,
                "currency": "COP",
            },
            "items": [
                {
                    "id": "1",
                    "description": detail.descripcion_unspsc or detail.objeto_contrato,
                    "classification": {
                        "scheme": "UNSPSC",
                        "id": detail.codigo_unspsc,
                        "description": detail.descripcion_unspsc or detail.codigo_unspsc,
                    },
                }
            ],
        },
        "awards": [
            {
                "id": award_id,
                "title": detail.objeto_contrato,
                "status": "active",
                "date": _to_iso_timestamp(detail.fecha_firma, fallback=detail.cutoff_date),
                "value": {
                    "amount": detail.valor_contrato,
                    "currency": "COP",
                },
                "suppliers": [
                    {
                        "id": supplier_party_id,
                        "name": detail.nombre_contratista,
                    }
                ],
            }
        ],
        "contracts": [contract_obj],
        "implementation": contract_obj["implementation"],
        "x_secop_lineage": {
            "dataset_version": detail.dataset_version,
            "cutoff_date": detail.cutoff_date,
            "lineage_hash": detail.lineage_hash,
            "source_dataset": detail.source_dataset,
            "codigo_divipola": detail.codigo_divipola,
            "flags_count": detail.flags_count,
            "max_severity": detail.max_severity,
            "red_flags": [
                {
                    "flag_id": rf.flag_id,
                    "rule_id": rf.rule_id,
                    "rule_name": rf.rule_name,
                    "legal_basis": rf.legal_basis,
                    "severity": rf.severity,
                    "metric_value": rf.metric_value,
                    "threshold_value": rf.threshold_value,
                    "rule_sql_hash": rf.rule_sql_hash,
                }
                for rf in detail.red_flags
            ],
        },
    }


def build_ocds_release_package(
    details: list[ContractDetail],
    *,
    uri: str,
    cutoff_date: str,
) -> OcdsReleasePackage:
    """Wrap one or more ContractDetail records in a standard OCDS 1.1 Release Package."""
    published = _to_iso_timestamp(cutoff_date)
    return OcdsReleasePackage(
        version="1.1",
        uri=uri,
        publishedDate=published,
        publisher=OcdsPublisher(
            name=OCDS_PUBLISHER_NAME,
            scheme=OCDS_PUBLISHER_SCHEME,
        ),
        license=OCDS_LICENSE_URL,
        releases=[build_ocds_release(d) for d in details],
    )
