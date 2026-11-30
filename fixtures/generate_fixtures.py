#!/usr/bin/env python3
"""Deterministic stratified fixture generator for SECOP Intelligence.

Generates compact (<1 MB), schema-valid JSONL/JSON fixtures in fixtures/ covering:
- SECOP II, SECOP I, and TVEC contracts (DECIMAL(18,2) strings, string IDs)
- DIVIPOLA (preserving leading zeros: 05001, 08001, etc.)
- UNSPSC (preserving leading zeros: 01010100, etc.)
- PACO / SIRI / DIAN sanctions
- Ground truth for Entity Resolution, Red Flags (Ley 80/1150), and RAG grounding evals
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

DATASET_VERSION = "2026.11-cut01"
CUTOFF_DATE = "2026-11-15"
FIXTURES_DIR = Path(__file__).resolve().parent

DIAN_PRIMES = [3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71]


def compute_dian_dv(nit_digits: str) -> str:
    """Compute official Colombian DIAN check digit (Dígito de Verificación)."""
    digits = [int(ch) for ch in nit_digits if ch.isdigit()]
    total = sum(d * DIAN_PRIMES[idx] for idx, d in enumerate(reversed(digits)))
    remainder = total % 11
    return str(remainder if remainder in (0, 1) else 11 - remainder)


def fmt_decimal(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def format_nit_variant(nit_base: str, style: int) -> str:
    dv = compute_dian_dv(nit_base)
    if style == 0:
        return f"{nit_base}-{dv}"
    if style == 1:
        return f"{nit_base[:3]}.{nit_base[3:6]}.{nit_base[6:]}-{dv}"
    if style == 2:
        return f"00{nit_base}"
    return nit_base


DIVIPOLA_ROWS = [
    {"codigo_divipola": "05001", "codigo_departamento": "05", "departamento": "Antioquia", "municipio": "Medellín", "region": "Andina"},
    {"codigo_divipola": "05088", "codigo_departamento": "05", "departamento": "Antioquia", "municipio": "Bello", "region": "Andina"},
    {"codigo_divipola": "08001", "codigo_departamento": "08", "departamento": "Atlántico", "municipio": "Barranquilla", "region": "Caribe"},
    {"codigo_divipola": "11001", "codigo_departamento": "11", "departamento": "Bogotá D.C.", "municipio": "Bogotá D.C.", "region": "Andina"},
    {"codigo_divipola": "13001", "codigo_departamento": "13", "departamento": "Bolívar", "municipio": "Cartagena de Indias", "region": "Caribe"},
    {"codigo_divipola": "25754", "codigo_departamento": "25", "departamento": "Cundinamarca", "municipio": "Soacha", "region": "Andina"},
    {"codigo_divipola": "68001", "codigo_departamento": "68", "departamento": "Santander", "municipio": "Bucaramanga", "region": "Andina"},
    {"codigo_divipola": "76001", "codigo_departamento": "76", "departamento": "Valle del Cauca", "municipio": "Cali", "region": "Pacífica"},
]

UNSPSC_ROWS = [
    {"codigo_unspsc": "01010100", "codigo_segmento": "01", "codigo_familia": "0101", "descripcion_unspsc": "Insumos y equipos agropecuarios rurales", "sector": "Agropecuario"},
    {"codigo_unspsc": "43211500", "codigo_segmento": "43", "codigo_familia": "4321", "descripcion_unspsc": "Equipos de cómputo, servidores y plataforma digital", "sector": "Tecnología"},
    {"codigo_unspsc": "72101500", "codigo_segmento": "72", "codigo_familia": "7210", "descripcion_unspsc": "Mantenimiento y construcción de infraestructura vial y edificios", "sector": "Infraestructura"},
    {"codigo_unspsc": "80111600", "codigo_segmento": "80", "codigo_familia": "8011", "descripcion_unspsc": "Servicios profesionales de consultoría e interventoría", "sector": "Consultoría"},
    {"codigo_unspsc": "85101500", "codigo_segmento": "85", "codigo_familia": "8510", "descripcion_unspsc": "Servicios hospitalarios, telemedicina e insumos médicos", "sector": "Salud"},
    {"codigo_unspsc": "93141500", "codigo_segmento": "93", "codigo_familia": "9314", "descripcion_unspsc": "Programas de desarrollo social y alimentación escolar PAE", "sector": "Educación y Social"},
]

BUYERS = [
    ("890905211", "Alcaldía de Medellín", "05001"),
    ("890980084", "Alcaldía de Bello", "05088"),
    ("890102018", "Distrito Especial de Barranquilla", "08001"),
    ("899999061", "Secretaría Distrital de Salud de Bogotá", "11001"),
    ("890480184", "Alcaldía Mayor de Cartagena", "13001"),
    ("800094755", "Municipio de Soacha", "25754"),
    ("890201222", "Gobernación de Santander", "68001"),
    ("890399011", "Alcaldía de Santiago de Cali", "76001"),
    ("899999001", "Instituto Nacional de Vías INVIAS", "11001"),
    ("800197268", "Hospital Universitario del Valle", "76001"),
]

SUPPLIERS = [
    # (base_nit, canonical_name, aliases, founding_date, sanctioned)
    ("900412881", "CONSTRUCTORA ANDINA S.A.S.", ["CONSTRUCTORA ANDINA S.A.S.", "Constructora Andina SAS", "CONSTRUCTORA ANDINA S A S"], "2012-03-14", False),
    ("900523914", "INGENIERIA VIAL DEL CARIBE LTDA", ["INGENIERIA VIAL DEL CARIBE LTDA", "Ingeniería Vial del Caribe Limitada", "ING VIAL DEL CARIBE LTDA"], "2014-07-22", False),
    ("900634102", "TECNOLOGIA PUBLICA COLOMBIA S.A.S.", ["TECNOLOGIA PUBLICA COLOMBIA S.A.S.", "Tecnología Pública Colombia SAS"], "2016-01-19", False),
    ("900745219", "SALUD INTEGRAL IPS S.A.", ["SALUD INTEGRAL IPS S.A.", "Salud Integral IPS SA"], "2011-05-09", False),
    ("900856330", "SOLUCIONES LOGISTICAS DEL NORTE S.A.S.", ["SOLUCIONES LOGISTICAS DEL NORTE S.A.S.", "Soluciones Logísticas del Norte SAS"], "2018-09-03", False),
    ("900967441", "AGROINSUMOS DEL ORIENTE S.A.S.", ["AGROINSUMOS DEL ORIENTE S.A.S.", "Agroinsumos del Oriente SAS"], "2015-11-28", False),
    ("901078552", "CONSULTORES ESTRATEGICOS BOGOTA LTDA", ["CONSULTORES ESTRATEGICOS BOGOTA LTDA", "Consultores Estratégicos Bogotá Ltda."], "2013-02-11", False),
    ("901189663", "ALIMENTOS NUTRITIVOS DE COLOMBIA S.A.S.", ["ALIMENTOS NUTRITIVOS DE COLOMBIA S.A.S.", "Alimentos Nutritivos de Colombia SAS"], "2017-04-05", False),
    ("901290774", "OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.", ["OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.", "Obras y Pavimentos del Pacífico SAS"], "2010-08-17", False),
    ("901301885", "BIOMEDICA NACIONAL S.A.S.", ["BIOMEDICA NACIONAL S.A.S.", "Biomédica Nacional SAS"], "2019-06-20", False),
    # Sanctioned supplier in PACO
    ("901412996", "INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.", ["INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.", "Infraestructura Express del Caribe SAS"], "2018-02-15", True),
    ("901523107", "SUMINISTROS MEDICOS DEL ATLANTICO S.A.S.", ["SUMINISTROS MEDICOS DEL ATLANTICO S.A.S.", "Suministros Médicos del Atlántico SAS"], "2017-10-02", True),
    # Newly created shell-like supplier (<90 days before contract signing in 2026)
    ("901988201", "INVERSIONES RAPIDAS METROPOLITANAS S.A.S.", ["INVERSIONES RAPIDAS METROPOLITANAS S.A.S."], "2026-07-20", False),
    ("901989312", "COMERCIALIZADORA NUEVO HORIZONTE S.A.S.", ["COMERCIALIZADORA NUEVO HORIZONTE S.A.S."], "2026-08-05", False),
]

CONSORTIA = [
    {
        "nit_base": "901700111",
        "name": "CONSORCIO VIAL ANTIOQUIA 2025",
        "founding": "2025-01-10",
        "members": [
            ("900412881", "CONSTRUCTORA ANDINA S.A.S.", "60.00"),
            ("901290774", "OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.", "40.00"),
        ],
    },
    {
        "nit_base": "901700222",
        "name": "UT SALUD DIGITAL CARIBE",
        "founding": "2025-05-12",
        "members": [
            ("900634102", "TECNOLOGIA PUBLICA COLOMBIA S.A.S.", "50.00"),
            ("901523107", "SUMINISTROS MEDICOS DEL ATLANTICO S.A.S.", "30.00"),  # PACO sanctioned member!
            ("900745219", "SALUD INTEGRAL IPS S.A.", "20.00"),
        ],
    },
    {
        "nit_base": "901700333",
        "name": "CONSORCIO INFRAESTRUCTURA PACIFICO",
        "founding": "2024-11-01",
        "members": [
            ("901290774", "OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.", "55.00"),
            ("900523914", "INGENIERIA VIAL DEL CARIBE LTDA", "45.00"),
        ],
    },
    {
        "nit_base": "901700444",
        "name": "UT ALIMENTACION ESCOLAR DEL SUR",
        "founding": "2025-02-18",
        "members": [
            ("901189663", "ALIMENTOS NUTRITIVOS DE COLOMBIA S.A.S.", "70.00"),
            ("900856330", "SOLUCIONES LOGISTICAS DEL NORTE S.A.S.", "30.00"),
        ],
    },
]

PACO_SANCTIONS = [
    {
        "id_sancion": "PACO-2025-00142",
        "nit_sancionado": format_nit_variant("901412996", 0),
        "nombre_sancionado": "INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.",
        "fuente_sancion": "PACO",
        "tipo_sancion": "Inhabilidad por incumplimiento reiterado Ley 1474 Art. 90",
        "fecha_inicio_sancion": "2025-04-01",
        "fecha_fin_sancion": "2028-04-01",
        "monto_sancion": "420000000.00",
        "vigente": True,
    },
    {
        "id_sancion": "SIRI-2025-00891",
        "nit_sancionado": format_nit_variant("901523107", 1),
        "nombre_sancionado": "SUMINISTROS MEDICOS DEL ATLANTICO S.A.S.",
        "fuente_sancion": "SIRI",
        "tipo_sancion": "Multa y caducidad contractual ejecutoriada",
        "fecha_inicio_sancion": "2025-09-15",
        "fecha_fin_sancion": "2027-09-15",
        "monto_sancion": "185500000.00",
        "vigente": True,
    },
]

UNSPSC_BASE_VALUES = {
    "01010100": (Decimal("60000000.00"), Decimal("140000000.00")),
    "43211500": (Decimal("85000000.00"), Decimal("220000000.00")),
    "72101500": (Decimal("250000000.00"), Decimal("650000000.00")),
    "80111600": (Decimal("50000000.00"), Decimal("130000000.00")),
    "85101500": (Decimal("110000000.00"), Decimal("280000000.00")),
    "93141500": (Decimal("95000000.00"), Decimal("210000000.00")),
}

OBJECT_TEMPLATES = {
    "01010100": "Suministro de insumos agropecuarios y kits de asistencia técnica rural para pequeños productores en {mun}",
    "43211500": "Adquisición de equipos de cómputo, licenciamiento y modernización tecnológica institucional en {mun}",
    "72101500": "Obras de mantenimiento, rehabilitación de malla vial urbana y adecuación locativa en {mun}",
    "80111600": "Prestación de servicios profesionales de consultoría técnica, auditoría y estructuración de proyectos en {mun}",
    "85101500": "Suministro de insumos hospitalarios, dotación biomédica y servicios de telemedicina para red pública en {mun}",
    "93141500": "Operación logística y suministro de raciones del Programa de Alimentación Escolar PAE en {mun}",
}

DIVIPOLA_MAP = {row["codigo_divipola"]: row for row in DIVIPOLA_ROWS}


def make_contract(
    *,
    seq: int,
    source_dataset: str,
    buyer_idx: int,
    nit_contratista: str,
    nombre_contratista: str,
    es_consorcio_ut: bool,
    miembros: list[dict[str, str]],
    codigo_unspsc: str,
    modalidad: str,
    tipo_contrato: str,
    estado: str,
    objeto: str,
    fecha_pub: date,
    dias_pub: int,
    fecha_constitucion: str | None,
    numero_oferentes: int,
    valor_contrato: Decimal,
    valor_adiciones: Decimal,
    presupuesto_oficial: Decimal | None = None,
) -> dict:
    nit_b, nom_b, divipola = BUYERS[buyer_idx]
    prefix = {"secop_ii": "CO1.PCCNTR", "secop_i": "S1.CNTR", "tvec": "TVEC.OC"}[source_dataset]
    id_contrato = f"{prefix}.2026.{seq:05d}"
    id_proceso = f"PROC.{source_dataset.upper()}.2026.{seq:05d}"
    fecha_firma = fecha_pub + timedelta(days=dias_pub)
    fecha_inicio = fecha_firma + timedelta(days=5)
    fecha_fin = fecha_inicio + timedelta(days=180)
    valor_total = valor_contrato + valor_adiciones
    valor_pagado = (valor_total * Decimal("0.75")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    presupuesto = presupuesto_oficial or (valor_contrato * Decimal("1.04")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "id_contrato": id_contrato,
        "id_proceso": id_proceso,
        "source_dataset": source_dataset,
        "dataset_version": DATASET_VERSION,
        "cutoff_date": CUTOFF_DATE,
        "nit_entidad": format_nit_variant(nit_b, seq % 2),
        "nombre_entidad": nom_b,
        "codigo_divipola": divipola,
        "nit_contratista": nit_contratista,
        "nombre_contratista": nombre_contratista,
        "es_consorcio_ut": es_consorcio_ut,
        "miembros_consorcio_ut": miembros,
        "codigo_unspsc": codigo_unspsc,
        "modalidad_contratacion": modalidad,
        "tipo_contrato": tipo_contrato,
        "estado_contrato": estado,
        "objeto_contrato": objeto,
        "fecha_publicacion": fecha_pub.isoformat(),
        "fecha_firma": fecha_firma.isoformat(),
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "fecha_constitucion_contratista": fecha_constitucion,
        "numero_oferentes": numero_oferentes,
        "valor_contrato": fmt_decimal(valor_contrato),
        "valor_adiciones": fmt_decimal(valor_adiciones),
        "valor_pagado": fmt_decimal(valor_pagado),
        "presupuesto_oficial": fmt_decimal(presupuesto),
    }


def generate() -> None:
    rng = random.Random(20261115)
    contracts: list[dict] = []
    ground_truth_flags: dict[str, list[str]] = {}
    seq = 1

    clean_suppliers = [s for s in SUPPLIERS if not s[4] and s[3] < "2025-01-01"]
    modalities_clean = [
        ("Licitación Pública", "Obra", 4, 18),
        ("Selección Abreviada", "Suministro", 3, 12),
        ("Concurso de Méritos", "Consultoría", 3, 14),
        ("Acuerdo Marco de Precios", "Suministro", 5, 10),
        ("Contratación Directa", "Prestación de Servicios", 1, 7),
        ("Mínima Cuantía", "Compraventa", 3, 6),
    ]

    # 1. Generate 190 clean baseline contracts (spread across SECOP II, SECOP I, TVEC)
    start_date = date(2026, 1, 10)
    for idx in range(190):
        source = "secop_ii" if idx % 10 < 7 else ("secop_i" if idx % 10 < 9 else "tvec")
        buyer_idx = idx % len(BUYERS)
        sup_idx = (idx * 3 + buyer_idx) % len(clean_suppliers)
        sup_nit, _canon, aliases, founding, _sanc = clean_suppliers[sup_idx]
        unspsc = UNSPSC_ROWS[idx % len(UNSPSC_ROWS)]["codigo_unspsc"]
        low, high = UNSPSC_BASE_VALUES[unspsc]
        # Deterministic realistic Decimal value in range (avoid splitting clusters by spacing dates)
        factor = Decimal(str(round(rng.uniform(0.05, 0.92), 4)))
        val = (low + (high - low) * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        # Keep Contratación Directa values modest (< 80M) so clean rows don't accidentally form splitting
        mod, tipo, min_off, min_days = modalities_clean[idx % len(modalities_clean)]
        if source == "tvec":
            mod, tipo, min_off, min_days = "Acuerdo Marco de Precios", "Suministro", 4, 10
        if mod == "Contratación Directa":
            val = Decimal(str(rng.randint(25, 65))) * Decimal("1000000.00")
            unspsc = "80111600"
        adicion = (val * Decimal(str(round(rng.uniform(0.0, 0.18), 3)))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        pub = start_date + timedelta(days=(idx * 3) % 270)
        mun = DIVIPOLA_MAP[BUYERS[buyer_idx][2]]["municipio"]

        # Periodically assign a clean consortium (Consorcio Vial Antioquia 2025 or Infraestructura Pacifico)
        if idx % 25 == 0:
            cons = CONSORTIA[0] if idx % 50 == 0 else CONSORTIA[2]
            miembros = [
                {
                    "nit_miembro": format_nit_variant(m[0], idx % 3),
                    "nombre_miembro": m[1],
                    "porcentaje_participacion": m[2],
                }
                for m in cons["members"]
            ]
            c = make_contract(
                seq=seq,
                source_dataset="secop_ii",
                buyer_idx=buyer_idx,
                nit_contratista=format_nit_variant(cons["nit_base"], idx % 3),
                nombre_contratista=cons["name"],
                es_consorcio_ut=True,
                miembros=miembros,
                codigo_unspsc="72101500",
                modalidad="Licitación Pública",
                tipo_contrato="Obra",
                estado="En Ejecución",
                objeto=f"Construcción y mejoramiento de corredor vial estratégico departamental en {mun}",
                fecha_pub=pub,
                dias_pub=20,
                fecha_constitucion=cons["founding"],
                numero_oferentes=4,
                valor_contrato=Decimal("420000000.00"),
                valor_adiciones=Decimal("42000000.00"),
            )
        else:
            c = make_contract(
                seq=seq,
                source_dataset=source,
                buyer_idx=buyer_idx,
                nit_contratista=format_nit_variant(sup_nit, idx % 4),
                nombre_contratista=aliases[idx % len(aliases)],
                es_consorcio_ut=False,
                miembros=[],
                codigo_unspsc=unspsc,
                modalidad=mod,
                tipo_contrato=tipo,
                estado="En Ejecución" if idx % 3 != 0 else "Liquidado",
                objeto=OBJECT_TEMPLATES[unspsc].format(mun=mun),
                fecha_pub=pub,
                dias_pub=min_days + (idx % 7),
                fecha_constitucion=founding,
                numero_oferentes=min_off + (idx % 3),
                valor_contrato=val,
                valor_adiciones=adicion,
            )
        contracts.append(c)
        seq += 1

    # 2. Inject RF-001: CONTRACT_SPLITTING (Fraccionamiento de Contrato)
    # Cluster A: Alcaldía de Bello (buyer 1) + Soluciones Logísticas del Norte (900856330) — 4 direct contracts in 16 days
    split_base_a = date(2026, 4, 2)
    for k, amount_m in enumerate(["128000000.00", "134500000.00", "129000000.00", "132500000.00"]):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=1,
            nit_contratista=format_nit_variant("900856330", k % 3),
            nombre_contratista="SOLUCIONES LOGISTICAS DEL NORTE S.A.S.",
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc="93141500",
            modalidad="Contratación Directa",
            tipo_contrato="Suministro",
            estado="En Ejecución",
            objeto=f"Suministro logístico fraccionado fase {k + 1} para alimentación escolar PAE en Bello",
            fecha_pub=split_base_a + timedelta(days=k * 5),
            dias_pub=6,
            fecha_constitucion="2018-09-03",
            numero_oferentes=1,
            valor_contrato=Decimal(amount_m),
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-001")
        seq += 1

    # Cluster B: Alcaldía Mayor de Cartagena (buyer 4) + Agroinsumos del Oriente (900967441) — 3 direct contracts in 12 days
    split_base_b = date(2026, 6, 1)
    for k, amount_m in enumerate(["118000000.00", "121000000.00", "115000000.00"]):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=4,
            nit_contratista=format_nit_variant("900967441", k % 3),
            nombre_contratista="AGROINSUMOS DEL ORIENTE S.A.S.",
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc="01010100",
            modalidad="Contratación Directa",
            tipo_contrato="Suministro",
            estado="En Ejecución",
            objeto=f"Adquisición urgente lote {k + 1} de insumos agropecuarios rurales en Cartagena",
            fecha_pub=split_base_b + timedelta(days=k * 6),
            dias_pub=6,
            fecha_constitucion="2015-11-28",
            numero_oferentes=1,
            valor_contrato=Decimal(amount_m),
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-001")
        seq += 1

    # 3. Inject RF-002: EXCESSIVE_AMENDMENT (Adiciones > 50% Ley 80 Art. 40)
    rf2_cases = [
        (0, "900412881", "CONSTRUCTORA ANDINA S.A.S.", "72101500", Decimal("520000000.00"), Decimal("338000000.00"), "Rehabilitación de malla vial urbana con sobrecosto por adiciones en Medellín"),
        (2, "900523914", "INGENIERIA VIAL DEL CARIBE LTDA", "72101500", Decimal("480000000.00"), Decimal("295000000.00"), "Adecuación de drenajes pluviales y calzadas principales en Barranquilla"),
        (3, "900745219", "SALUD INTEGRAL IPS S.A.", "85101500", Decimal("210000000.00"), Decimal("136500000.00"), "Servicios de atención hospitalaria especializada con adición extraordinaria en Bogotá"),
        (6, "900634102", "TECNOLOGIA PUBLICA COLOMBIA S.A.S.", "43211500", Decimal("175000000.00"), Decimal("108500000.00"), "Plataforma de historia clínica y conectividad departamental en Bucaramanga"),
        (7, "901290774", "OBRAS Y PAVIMENTOS DEL PACIFICO S.A.S.", "72101500", Decimal("550000000.00"), Decimal("368500000.00"), "Mantenimiento de puentes vehiculares y señalización vial en Cali"),
        (8, "900412881", "Constructora Andina SAS", "72101500", Decimal("610000000.00"), Decimal("390400000.00"), "Estabilización de taludes en corredor nacional estratégico INVIAS"),
    ]
    for idx, (b_idx, s_nit, s_nom, unspsc, v_con, v_add, obj) in enumerate(rf2_cases):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=b_idx,
            nit_contratista=format_nit_variant(s_nit, idx % 3),
            nombre_contratista=s_nom,
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc=unspsc,
            modalidad="Licitación Pública",
            tipo_contrato="Obra" if unspsc == "72101500" else "Prestación de Servicios",
            estado="Modificado",
            objeto=obj,
            fecha_pub=date(2026, 2, 10) + timedelta(days=idx * 20),
            dias_pub=18,
            fecha_constitucion="2012-03-14",
            numero_oferentes=4,
            valor_contrato=v_con,
            valor_adiciones=v_add,
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-002")
        seq += 1

    # 4. Inject RF-003: SINGLE_BIDDER_COMPETITIVE (Oferente Único + Plazo < 5 días en licitación)
    rf3_cases = [
        (0, "900634102", "TECNOLOGIA PUBLICA COLOMBIA S.A.S.", "43211500", "Licitación Pública", Decimal("195000000.00"), 2, "Dotación de centro de monitoreo inteligente con pliegos de corto plazo en Medellín"),
        (2, "901189663", "ALIMENTOS NUTRITIVOS DE COLOMBIA S.A.S.", "93141500", "Selección Abreviada", Decimal("188000000.00"), 3, "Suministro de alimentación escolar PAE con único proponente en Barranquilla"),
        (4, "900523914", "INGENIERIA VIAL DEL CARIBE LTDA", "72101500", "Licitación Pública", Decimal("470000000.00"), 2, "Pavimentación de vías secundarias turísticas con único oferente en Cartagena"),
        (5, "901078552", "CONSULTORES ESTRATEGICOS BOGOTA LTDA", "80111600", "Selección Abreviada", Decimal("112000000.00"), 3, "Consultoría de actualización catastral multipropósito en Soacha"),
        (6, "901301885", "BIOMEDICA NACIONAL S.A.S.", "85101500", "Licitación Pública", Decimal("240000000.00"), 1, "Adquisición de equipos de imagenología hospitalaria con ventana reducida en Bucaramanga"),
        (9, "900745219", "SALUD INTEGRAL IPS S.A.", "85101500", "Selección Abreviada", Decimal("225000000.00"), 2, "Suministro de reactivos de laboratorio clínico con oferente único en Cali"),
    ]
    for idx, (b_idx, s_nit, s_nom, unspsc, mod, val, d_pub, obj) in enumerate(rf3_cases):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=b_idx,
            nit_contratista=format_nit_variant(s_nit, idx % 3),
            nombre_contratista=s_nom,
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc=unspsc,
            modalidad=mod,
            tipo_contrato="Suministro",
            estado="En Ejecución",
            objeto=obj,
            fecha_pub=date(2026, 3, 5) + timedelta(days=idx * 17),
            dias_pub=d_pub,
            fecha_constitucion="2015-04-01",
            numero_oferentes=1,
            valor_contrato=val,
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-003")
        seq += 1

    # 5. Inject RF-004: SANCTIONED_OR_NEW_SUPPLIER (PACO sancionado directo, UT con sancionado, o empresa <90 días >500M)
    # 5a. Direct PACO sanctioned supplier
    for idx, (b_idx, s_nit, s_nom, unspsc, val, obj) in enumerate([
        (2, "901412996", "INFRAESTRUCTURA EXPRESS DEL CARIBE S.A.S.", "72101500", Decimal("410000000.00"), "Reparación de vías alimentadoras adjudicada a contratista con sanción PACO vigente en Barranquilla"),
        (4, "901412996", "Infraestructura Express del Caribe SAS", "72101500", Decimal("390000000.00"), "Mantenimiento de alcantarillado pluvial contratado con proveedor inhabilitado en Cartagena"),
        (9, "901523107", "SUMINISTROS MEDICOS DEL ATLANTICO S.A.S.", "85101500", Decimal("230000000.00"), "Compra de insumos quirúrgicos hospitalarios con proveedor reportado en SIRI en Cali"),
    ]):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=b_idx,
            nit_contratista=format_nit_variant(s_nit, idx % 3),
            nombre_contratista=s_nom,
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc=unspsc,
            modalidad="Selección Abreviada",
            tipo_contrato="Obra" if unspsc == "72101500" else "Suministro",
            estado="En Ejecución",
            objeto=obj,
            fecha_pub=date(2026, 5, 1) + timedelta(days=idx * 15),
            dias_pub=12,
            fecha_constitucion="2018-02-15",
            numero_oferentes=3,
            valor_contrato=val,
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-004")
        seq += 1

    # 5b. UT Salud Digital Caribe (contains sanctioned member 901523107!)
    ut_caribe = CONSORTIA[1]
    ut_members = [
        {"nit_miembro": format_nit_variant(m[0], 0), "nombre_miembro": m[1], "porcentaje_participacion": m[2]}
        for m in ut_caribe["members"]
    ]
    c_ut = make_contract(
        seq=seq,
        source_dataset="secop_ii",
        buyer_idx=3,
        nit_contratista=format_nit_variant(ut_caribe["nit_base"], 0),
        nombre_contratista=ut_caribe["name"],
        es_consorcio_ut=True,
        miembros=ut_members,
        codigo_unspsc="85101500",
        modalidad="Licitación Pública",
        tipo_contrato="Suministro",
        estado="En Ejecución",
        objeto="Implementación de red de telemedicina y suministro médico digital ejecutado por UT Salud Digital Caribe en Bogotá",
        fecha_pub=date(2026, 6, 10),
        dias_pub=18,
        fecha_constitucion=ut_caribe["founding"],
        numero_oferentes=3,
        valor_contrato=Decimal("265000000.00"),
        valor_adiciones=Decimal("0.00"),
    )
    contracts.append(c_ut)
    ground_truth_flags.setdefault(c_ut["id_contrato"], []).append("RF-004")
    seq += 1

    # 5c. Newly incorporated suppliers (< 90 days) winning > 500M COP
    for idx, (b_idx, s_nit, s_nom, founding, pub_d, val, obj) in enumerate([
        (0, "901988201", "INVERSIONES RAPIDAS METROPOLITANAS S.A.S.", "2026-07-20", date(2026, 8, 25), Decimal("620000000.00"), "Obras civiles metropolitanas adjudicadas a empresa recién constituida en Medellín"),
        (7, "901989312", "COMERCIALIZADORA NUEVO HORIZONTE S.A.S.", "2026-08-05", date(2026, 9, 10), Decimal("580000000.00"), "Suministro masivo de obra y dotación vial con contratista constituido hace 48 días en Cali"),
    ]):
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=b_idx,
            nit_contratista=format_nit_variant(s_nit, idx),
            nombre_contratista=s_nom,
            es_consorcio_ut=False,
            miembros=[],
            codigo_unspsc="72101500",
            modalidad="Licitación Pública",
            tipo_contrato="Obra",
            estado="En Ejecución",
            objeto=obj,
            fecha_pub=pub_d,
            dias_pub=12,
            fecha_constitucion=founding,
            numero_oferentes=3,
            valor_contrato=val,
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-004")
        seq += 1

    # 6. Inject RF-005: STATISTICAL_VALUE_OUTLIER (Outlier robusto MAD/IQR por clase UNSPSC)
    rf5_cases = [
        (0, "900634102", "TECNOLOGIA PUBLICA COLOMBIA S.A.S.", "43211500", Decimal("1850000000.00"), "Mega adquisición atípica de centro de datos y supercómputo municipal en Medellín"),
        (3, "901078552", "CONSULTORES ESTRATEGICOS BOGOTA LTDA", "80111600", Decimal("1150000000.00"), "Consultoría estratégica de transformación digital hospitalaria con monto atípico en Bogotá"),
        (6, "900967441", "AGROINSUMOS DEL ORIENTE S.A.S.", "01010100", Decimal("1240000000.00"), "Suministro extraordinario de maquinaria e insumos agropecuarios departamentales en Bucaramanga"),
        (8, "901700333", "CONSORCIO INFRAESTRUCTURA PACIFICO", "72101500", Decimal("4950000000.00"), "Intervención mayor de corredor vial interdepartamental de alto valor INVIAS"),
        (1, "901700444", "UT ALIMENTACION ESCOLAR DEL SUR", "93141500", Decimal("1980000000.00"), "Operación integral anual del Programa de Alimentación Escolar PAE con monto extraordinario en Bello"),
    ]
    for idx, (b_idx, s_nit, s_nom, unspsc, val, obj) in enumerate(rf5_cases):
        is_cons = s_nit in {"901700333", "901700444"}
        miembros = []
        if is_cons:
            cons = next(x for x in CONSORTIA if x["nit_base"] == s_nit)
            miembros = [
                {"nit_miembro": format_nit_variant(m[0], 0), "nombre_miembro": m[1], "porcentaje_participacion": m[2]}
                for m in cons["members"]
            ]
        c = make_contract(
            seq=seq,
            source_dataset="secop_ii",
            buyer_idx=b_idx,
            nit_contratista=format_nit_variant(s_nit, idx % 2),
            nombre_contratista=s_nom,
            es_consorcio_ut=is_cons,
            miembros=miembros,
            codigo_unspsc=unspsc,
            modalidad="Licitación Pública",
            tipo_contrato="Obra" if unspsc == "72101500" else "Suministro",
            estado="En Ejecución",
            objeto=obj,
            fecha_pub=date(2026, 4, 15) + timedelta(days=idx * 22),
            dias_pub=18,
            fecha_constitucion="2015-01-01",
            numero_oferentes=4,
            valor_contrato=val,
            valor_adiciones=Decimal("0.00"),
        )
        contracts.append(c)
        ground_truth_flags.setdefault(c["id_contrato"], []).append("RF-005")
        seq += 1

    # Write split Bronze source JSONL files
    by_source: dict[str, list[dict]] = {"secop_ii": [], "secop_i": [], "tvec": []}
    for c in contracts:
        by_source[c["source_dataset"]].append(c)

    for src, rows in by_source.items():
        out_path = FIXTURES_DIR / f"{src}_sample.jsonl"
        with out_path.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Write reference dimension fixtures
    for fname, rows in [
        ("divipola_sample.jsonl", DIVIPOLA_ROWS),
        ("unspsc_sample.jsonl", UNSPSC_ROWS),
        ("paco_sanciones_sample.jsonl", PACO_SANCTIONS),
    ]:
        with (FIXTURES_DIR / fname).open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Ground truth for Entity Resolution evaluation
    gt_entities = {
        "dataset_version": DATASET_VERSION,
        "expected_canonical_suppliers": [
            {"nit_canonical": s[0], "canonical_name": s[1], "aliases": s[2], "sanctioned": s[4]}
            for s in SUPPLIERS
        ],
        "expected_consortia": [
            {
                "nit_canonical": c["nit_base"],
                "canonical_name": c["name"],
                "member_nits": [m[0] for m in c["members"]],
            }
            for c in CONSORTIA
        ],
    }
    (FIXTURES_DIR / "ground_truth_entities.json").write_text(
        json.dumps(gt_entities, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Ground truth for Red Flags calibration
    gt_rf = {
        "dataset_version": DATASET_VERSION,
        "total_contracts": len(contracts),
        "labeled_flagged_contracts": ground_truth_flags,
    }
    (FIXTURES_DIR / "ground_truth_red_flags.json").write_text(
        json.dumps(gt_rf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Forensic RAG benchmark questions (8 answerable + 2 out-of-scope refusal tests)
    rag_questions = [
        {
            "id": "RAG-01",
            "question": "¿Qué contratos de malla vial en Medellín presentan sobrecosto por adiciones superiores al 50%?",
            "filters": {"departamento": "Antioquia", "only_flagged": True},
            "expect_grounded": True,
            "expected_keywords": ["Medellín", "adiciones"],
        },
        {
            "id": "RAG-02",
            "question": "¿Cuáles contratos de alimentación escolar PAE en Bello tienen alertas de fraccionamiento?",
            "filters": {"departamento": "Antioquia", "only_flagged": True},
            "expect_grounded": True,
            "expected_keywords": ["PAE", "Bello"],
        },
        {
            "id": "RAG-03",
            "question": "¿Qué contrato ejecutó UT Salud Digital Caribe para telemedicina en Bogotá?",
            "filters": {"departamento": "Bogotá D.C."},
            "expect_grounded": True,
            "expected_keywords": ["UT SALUD DIGITAL CARIBE", "telemedicina"],
        },
        {
            "id": "RAG-04",
            "question": "¿Qué contratos tiene Infraestructura Express del Caribe con sanción PACO vigente?",
            "filters": {"only_flagged": True},
            "expect_grounded": True,
            "expected_keywords": ["INFRAESTRUCTURA EXPRESS"],
        },
        {
            "id": "RAG-05",
            "question": "¿Cuál es el contrato de supercómputo y centro de datos atípico en Medellín?",
            "filters": {"departamento": "Antioquia"},
            "expect_grounded": True,
            "expected_keywords": ["supercómputo", "Medellín"],
        },
        {
            "id": "RAG-06",
            "question": "¿Qué contratos de insumos agropecuarios rurales se firmaron en Cartagena con alerta?",
            "filters": {"departamento": "Bolívar", "only_flagged": True},
            "expect_grounded": True,
            "expected_keywords": ["agropecuarios", "Cartagena"],
        },
        {
            "id": "RAG-07",
            "question": "¿Qué licitaciones de equipos hospitalarios o imagenología en Bucaramanga tuvieron único oferente?",
            "filters": {"departamento": "Santander", "only_flagged": True},
            "expect_grounded": True,
            "expected_keywords": ["Bucaramanga"],
        },
        {
            "id": "RAG-08",
            "question": "¿Qué obras de infraestructura vial de alto valor contrató INVIAS con Consorcio Infraestructura Pacífico?",
            "filters": {},
            "expect_grounded": True,
            "expected_keywords": ["CONSORCIO INFRAESTRUCTURA PACIFICO"],
        },
        {
            "id": "RAG-09-REFUSAL",
            "question": "¿Qué contratos de cohetes espaciales orbitales firmó la Gobernación de Marte en 1995?",
            "filters": {},
            "expect_grounded": False,
            "expected_keywords": [],
        },
        {
            "id": "RAG-10-REFUSAL",
            "question": "¿Cuánto gastó la Alcaldía de Leticia en submarinos nucleares en el departamento de Amazonas?",
            "filters": {"departamento": "Amazonas"},
            "expect_grounded": False,
            "expected_keywords": [],
        },
    ]
    (FIXTURES_DIR / "rag_eval_questions.json").write_text(
        json.dumps(rag_questions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"Generated {len(contracts)} stratified contracts "
        f"(secop_ii={len(by_source['secop_ii'])}, secop_i={len(by_source['secop_i'])}, tvec={len(by_source['tvec'])}) "
        f"and {len(ground_truth_flags)} labeled red-flag contracts in {FIXTURES_DIR}"
    )


if __name__ == "__main__":
    generate()
