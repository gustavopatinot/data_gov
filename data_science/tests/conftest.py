"""Self-contained DuckDB fixture builder for DS unit & integration tests.

Constructs a temporary DuckDB database directly from fixtures/ conforming 1:1
to `gold_contracts`, `stg_ut_members`, and `stg_paco_sanciones` schemas from
contracts/gold_analytics.schema.json, allowing DS tests to run independently of DE.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import pytest

from data_science.common import CENT, ZERO_COP, sha256_hex, to_decimal
from data_science.entity_resolution.nit_utils import normalize_nit
from data_science.run_batch import run_ds_batch

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"
CONTRACTS_DIR = REPO_ROOT / "contracts"


def build_fixture_duckdb(db_path: Path, fixtures_dir: Path = FIXTURES_DIR) -> Path:
    """Create a self-contained DuckDB with `gold_contracts`, `stg_ut_members`, and `stg_paco_sanciones`."""
    divipola = {
        row["codigo_divipola"]: row
        for row in (
            json.loads(line)
            for line in (fixtures_dir / "divipola_sample.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    unspsc = {
        row["codigo_unspsc"]: row
        for row in (
            json.loads(line)
            for line in (fixtures_dir / "unspsc_sample.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    paco_rows = [
        json.loads(line)
        for line in (fixtures_dir / "paco_sanciones_sample.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    sanctioned_nits = {
        normalize_nit(r["nit_sancionado"]) for r in paco_rows if bool(r["vigente"])
    }

    raw_contracts = []
    for fname in ("secop_ii_sample.jsonl", "secop_i_sample.jsonl", "tvec_sample.jsonl"):
        for line in (fixtures_dir / fname).read_text(encoding="utf-8").splitlines():
            if line.strip():
                raw_contracts.append(json.loads(line))

    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE main.stg_paco_sanciones (
                id_sancion VARCHAR PRIMARY KEY,
                nit_sancionado VARCHAR NOT NULL,
                nit_sancionado_norm VARCHAR NOT NULL,
                nombre_sancionado VARCHAR NOT NULL,
                fuente_sancion VARCHAR NOT NULL,
                tipo_sancion VARCHAR NOT NULL,
                fecha_inicio_sancion DATE NOT NULL,
                fecha_fin_sancion DATE NOT NULL,
                monto_sancion DECIMAL(18,2) NOT NULL,
                vigente BOOLEAN NOT NULL
            )
            """
        )
        con.executemany(
            "INSERT INTO main.stg_paco_sanciones VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["id_sancion"],
                    r["nit_sancionado"],
                    normalize_nit(r["nit_sancionado"]),
                    r["nombre_sancionado"],
                    r["fuente_sancion"],
                    r["tipo_sancion"],
                    date.fromisoformat(r["fecha_inicio_sancion"]),
                    date.fromisoformat(r["fecha_fin_sancion"]),
                    to_decimal(r["monto_sancion"], CENT),
                    bool(r["vigente"]),
                )
                for r in paco_rows
            ],
        )

        con.execute(
            """
            CREATE TABLE main.stg_ut_members (
                id_contrato VARCHAR NOT NULL,
                nit_miembro VARCHAR NOT NULL,
                nit_miembro_norm VARCHAR NOT NULL,
                nombre_miembro VARCHAR NOT NULL,
                porcentaje_participacion DECIMAL(6,2) NOT NULL
            )
            """
        )

        con.execute(
            """
            CREATE TABLE main.gold_contracts (
                id_contrato VARCHAR PRIMARY KEY,
                ocid VARCHAR NOT NULL,
                id_proceso VARCHAR NOT NULL,
                source_dataset VARCHAR NOT NULL,
                dataset_version VARCHAR NOT NULL,
                cutoff_date DATE NOT NULL,
                nit_entidad_raw VARCHAR NOT NULL,
                nit_entidad_norm VARCHAR NOT NULL,
                nombre_entidad VARCHAR NOT NULL,
                codigo_divipola VARCHAR NOT NULL,
                departamento VARCHAR NOT NULL,
                municipio VARCHAR NOT NULL,
                region VARCHAR NOT NULL,
                nit_contratista_raw VARCHAR NOT NULL,
                nit_contratista_norm VARCHAR NOT NULL,
                nombre_contratista VARCHAR NOT NULL,
                es_consorcio_ut BOOLEAN NOT NULL,
                codigo_unspsc VARCHAR NOT NULL,
                codigo_familia_unspsc VARCHAR NOT NULL,
                descripcion_unspsc VARCHAR NOT NULL,
                sector VARCHAR NOT NULL,
                modalidad_contratacion VARCHAR NOT NULL,
                tipo_contrato VARCHAR NOT NULL,
                estado_contrato VARCHAR NOT NULL,
                objeto_contrato VARCHAR NOT NULL,
                fecha_publicacion DATE NOT NULL,
                fecha_firma DATE NOT NULL,
                fecha_inicio DATE NOT NULL,
                fecha_fin DATE NOT NULL,
                fecha_constitucion_contratista DATE,
                dias_publicacion INTEGER NOT NULL,
                numero_oferentes INTEGER NOT NULL,
                valor_contrato DECIMAL(18,2) NOT NULL,
                valor_adiciones DECIMAL(18,2) NOT NULL,
                valor_total DECIMAL(18,2) NOT NULL,
                valor_pagado DECIMAL(18,2) NOT NULL,
                presupuesto_oficial DECIMAL(18,2) NOT NULL,
                ratio_adiciones_pct DECIMAL(10,2) NOT NULL,
                tiene_sancion_paco BOOLEAN NOT NULL,
                lineage_hash VARCHAR NOT NULL
            )
            """
        )

        gold_rows = []
        ut_rows = []
        for c in raw_contracts:
            cid = c["id_contrato"]
            src = c["source_dataset"]
            ocid = f"ocds-colombia-{src}-{cid.replace('.', '_')}"
            nit_ent_norm = normalize_nit(c["nit_entidad"])
            nit_con_norm = normalize_nit(c["nit_contratista"])
            div = divipola[c["codigo_divipola"]]
            uns = unspsc[c["codigo_unspsc"]]

            f_pub = date.fromisoformat(c["fecha_publicacion"])
            f_firma = date.fromisoformat(c["fecha_firma"])
            f_ini = date.fromisoformat(c["fecha_inicio"])
            f_fin = date.fromisoformat(c["fecha_fin"])
            f_const = (
                date.fromisoformat(c["fecha_constitucion_contratista"])
                if c["fecha_constitucion_contratista"]
                else None
            )
            dias_pub = (f_firma - f_pub).days

            v_con = to_decimal(c["valor_contrato"], CENT)
            v_add = to_decimal(c["valor_adiciones"], CENT)
            v_tot = (v_con + v_add).quantize(CENT, rounding=ROUND_HALF_UP)
            v_pag = to_decimal(c["valor_pagado"], CENT)
            v_pre = to_decimal(c["presupuesto_oficial"], CENT)
            ratio = (
                ((v_add * Decimal("100")) / v_con).quantize(CENT, rounding=ROUND_HALF_UP)
                if v_con > ZERO_COP
                else ZERO_COP
            )
            tiene_sanc = nit_con_norm in sanctioned_nits
            l_hash = sha256_hex(
                cid,
                src,
                c["dataset_version"],
                c["cutoff_date"],
                nit_ent_norm,
                nit_con_norm,
                str(v_con),
                str(v_add),
            )

            gold_rows.append(
                (
                    cid,
                    ocid,
                    c["id_proceso"],
                    src,
                    c["dataset_version"],
                    date.fromisoformat(c["cutoff_date"]),
                    c["nit_entidad"],
                    nit_ent_norm,
                    c["nombre_entidad"],
                    c["codigo_divipola"],
                    div["departamento"],
                    div["municipio"],
                    div["region"],
                    c["nit_contratista"],
                    nit_con_norm,
                    c["nombre_contratista"],
                    bool(c["es_consorcio_ut"]),
                    c["codigo_unspsc"],
                    uns["codigo_familia"],
                    uns["descripcion_unspsc"],
                    uns["sector"],
                    c["modalidad_contratacion"],
                    c["tipo_contrato"],
                    c["estado_contrato"],
                    c["objeto_contrato"],
                    f_pub,
                    f_firma,
                    f_ini,
                    f_fin,
                    f_const,
                    dias_pub,
                    int(c["numero_oferentes"]),
                    v_con,
                    v_add,
                    v_tot,
                    v_pag,
                    v_pre,
                    ratio,
                    tiene_sanc,
                    l_hash,
                )
            )

            for m in c.get("miembros_consorcio_ut", []):
                ut_rows.append(
                    (
                        cid,
                        m["nit_miembro"],
                        normalize_nit(m["nit_miembro"]),
                        m["nombre_miembro"],
                        to_decimal(m["porcentaje_participacion"], CENT),
                    )
                )

        con.executemany(
            f"INSERT INTO main.gold_contracts VALUES ({', '.join(['?'] * 40)})",
            gold_rows,
        )
        if ut_rows:
            con.executemany(
                "INSERT INTO main.stg_ut_members VALUES (?, ?, ?, ?, ?)",
                ut_rows,
            )
    finally:
        con.close()
    return db_path


@pytest.fixture(scope="session")
def ds_batch_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Session-scoped self-contained DuckDB + DS Gold batch output built from fixtures/."""
    work_dir = tmp_path_factory.mktemp("secop_ds_test")
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = build_fixture_duckdb(data_dir / "secop.duckdb", fixtures_dir=FIXTURES_DIR)
    summary = run_ds_batch(db_path=db_path, data_dir=data_dir, fixtures_dir=FIXTURES_DIR)
    assert summary["status"] == "ok", f"DS batch failed in fixture setup: {summary}"
    return {
        "db_path": db_path,
        "data_dir": data_dir,
        "gold_dir": data_dir / "gold",
        "index_path": data_dir / "hybrid_index.joblib",
        "fixtures_dir": FIXTURES_DIR,
        "contracts_dir": CONTRACTS_DIR,
    }
