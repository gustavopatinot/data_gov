"""Entity Resolution, UT/Consorcio disaggregation, PACO propagation, and Graph Builder.

Materializes three DS Gold tables into DuckDB matching contracts/gold_analytics.schema.json:
- gold_resolved_entities
- gold_ut_memberships
- gold_entity_graph_edges
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from rapidfuzz import fuzz

from data_science.common import (
    CENT,
    FOUR_DP,
    ZERO_COP,
    find_table_qualified,
    fmt_decimal,
    get_table_columns,
    parse_iso_date,
    sha256_hex,
    to_decimal,
)
from data_science.entity_resolution.nit_utils import (
    extract_raw_dv,
    make_entity_id,
    normalize_entity_name,
    normalize_nit,
    validate_dian_dv,
)


@dataclass
class EntityCluster:
    """Mutable accumulator for a canonical resolved entity."""

    entity_id: str
    nit_canonical: str
    entity_type: str  # BUYER | SUPPLIER | CONSORTIUM_UT
    raw_names: Counter[str] = field(default_factory=Counter)
    raw_nits: set[str] = field(default_factory=set)
    total_contratos: int = 0
    valor_total_cop: Decimal = ZERO_COP
    tiene_sancion_paco: bool = False
    cluster_confidence: Decimal = Decimal("1.0000")


def _choose_canonical_name(name_counts: Counter[str]) -> str:
    """Select canonical legal name deterministically from observed aliases.

    Prefers uppercase standardized forms (e.g. 'CONSTRUCTORA ANDINA S.A.S.')
    over title-case or abbreviated variants while preserving exact buyer names.
    """
    if not name_counts:
        return "UNKNOWN"
    candidates = list(name_counts.keys())
    if len(candidates) == 1:
        return candidates[0]

    def _rank(name: str) -> tuple[int, int, int, int, str]:
        is_upper = 1 if name == name.upper() else 0
        # Prefer standard dotted legal form ('S.A.S.', 'S.A.', 'LTDA') over spaced 'S A S'
        has_spaced_acronym = 1 if re.search(r"\bS\s+A(\s+S)?\b", name) else 0
        has_std_suffix = 1 if re.search(r"(S\.A\.S\.|S\.A\.|LTDA)\s*$", name) else 0
        return (
            is_upper,
            1 - has_spaced_acronym,
            has_std_suffix,
            len(name),
            name_counts[name],
        )

    # Sort descending by quality tuple, tie-breaking deterministically by lexicographic name
    return max(candidates, key=lambda n: (_rank(n), n))


def _compute_dv_valido(nit_canonical: str, raw_nits: set[str]) -> bool:
    """Verify DIAN check digit across all raw NITs carrying an explicit DV suffix."""
    nits_with_dv = [rn for rn in raw_nits if extract_raw_dv(rn) is not None]
    if nits_with_dv:
        return all(validate_dian_dv(rn) for rn in nits_with_dv)
    return len(nit_canonical) >= 5 and nit_canonical.isdigit()


def _compute_splink_cluster_probabilities(
    records: list[dict[str, Any]],
) -> dict[str, Decimal]:
    """Compute probabilistic entity cluster confidence via Splink DuckDB Linker.

    Uses an isolated in-memory DuckDB connection with deterministic Fellegi-Sunter
    m/u priors on canonical NIT and normalized legal name, returning per-NIT
    average match probability in [0.0000, 1.0000].
    """
    if len(records) < 2:
        return {}

    try:
        import splink.comparison_library as cl
        from splink import DuckDBAPI, Linker, SettingsCreator, block_on

        arrow_input = pa.table(
            {
                "unique_id": pa.array([r["unique_id"] for r in records], type=pa.int64()),
                "nit_canonical": pa.array([r["nit_canonical"] for r in records], type=pa.string()),
                "name_norm": pa.array([r["name_norm"] for r in records], type=pa.string()),
                "first_token": pa.array([r["first_token"] for r in records], type=pa.string()),
            }
        )

        settings = SettingsCreator(
            link_type="dedupe_only",
            unique_id_column_name="unique_id",
            probability_two_random_records_match=0.05,
            blocking_rules_to_generate_predictions=[
                block_on("nit_canonical"),
                block_on("first_token"),
            ],
            comparisons=[
                cl.ExactMatch("nit_canonical").configure(
                    m_probabilities=[0.995, 0.005],
                    u_probabilities=[0.001, 0.999],
                ),
                cl.JaroWinklerAtThresholds("name_norm", [0.92, 0.80]).configure(
                    m_probabilities=[0.85, 0.12, 0.03],
                    u_probabilities=[0.01, 0.04, 0.95],
                ),
            ],
        )

        db_api = DuckDBAPI()
        linker = Linker(arrow_input, settings, db_api=db_api)
        preds = linker.inference.predict(threshold_match_probability=0.5)
        df_preds = preds.as_record_dict()

        probs_by_nit: dict[str, list[Decimal]] = defaultdict(list)
        for row in df_preds:
            nit_l = row.get("nit_canonical_l")
            nit_r = row.get("nit_canonical_r")
            if nit_l and nit_l == nit_r:
                prob_raw = row.get("match_probability")
                if prob_raw is not None:
                    probs_by_nit[str(nit_l)].append(
                        Decimal(f"{min(1.0, max(0.0, float(prob_raw))):.4f}")
                    )

        result: dict[str, Decimal] = {}
        for nit, probs in probs_by_nit.items():
            avg_prob = sum(probs, Decimal("0")) / Decimal(len(probs))
            result[nit] = avg_prob.quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        return result
    except Exception:
        # Graceful fallback to RapidFuzz scoring if Splink cannot form pairs on tiny datasets
        return {}


def _compute_cluster_confidence(
    canonical_name: str,
    aliases: list[str],
    splink_prob: Decimal | None,
) -> Decimal:
    """Combine deterministic NIT match + Splink probability + RapidFuzz alias similarity."""
    if len(aliases) <= 1:
        return Decimal("1.0000")

    canon_norm = normalize_entity_name(canonical_name)
    sims: list[Decimal] = []
    for alias in aliases:
        alias_norm = normalize_entity_name(alias)
        score = fuzz.WRatio(canon_norm, alias_norm) / 100.0
        sims.append(Decimal(f"{min(1.0, max(0.0, score)):.4f}"))
    avg_fuzzy = sum(sims, Decimal("0")) / Decimal(len(sims))

    if splink_prob is not None:
        blended = (Decimal("0.60") * splink_prob) + (Decimal("0.40") * avg_fuzzy)
    else:
        # Deterministic NIT canonical match carries 0.70 weight + 0.30 RapidFuzz verification
        blended = Decimal("0.7000") + (Decimal("0.30") * avg_fuzzy)

    clamped = min(Decimal("1.0000"), max(Decimal("0.0000"), blended))
    return clamped.quantize(FOUR_DP, rounding=ROUND_HALF_UP)


def _load_sanctioned_nits(con: duckdb.DuckDBPyConnection) -> set[str]:
    """Load all active PACO/SIRI/DIAN/Contraloría sanctioned canonical NITs."""
    sanctioned: set[str] = set()

    # 1. From stg_paco_sanciones (or bronze_paco_sanciones) if present
    for candidate_table in ("stg_paco_sanciones", "bronze_paco_sanciones", "paco_sanciones"):
        qualified = find_table_qualified(con, candidate_table)
        if not qualified:
            continue
        cols = get_table_columns(con, qualified)
        nit_col = next(
            (
                c
                for c in (
                    "nit_sancionado_norm",
                    "nit_sancionado",
                    "nit_sancionado_raw",
                    "nit_norm",
                )
                if c in cols
            ),
            None,
        )
        if not nit_col:
            continue
        where_clause = "WHERE vigente = TRUE" if "vigente" in cols else ""
        rows = con.execute(f"SELECT {nit_col} FROM {qualified} {where_clause}").fetchall()
        for (raw_nit,) in rows:
            if raw_nit:
                sanctioned.add(normalize_nit(str(raw_nit)))
        break

    # 2. Also include any contractor already marked tiene_sancion_paco = TRUE in gold_contracts
    gold_contracts_tbl = find_table_qualified(con, "gold_contracts")
    if gold_contracts_tbl:
        rows = con.execute(
            f"""
            SELECT DISTINCT nit_contratista_norm
            FROM {gold_contracts_tbl}
            WHERE tiene_sancion_paco = TRUE
            """
        ).fetchall()
        for (nit_val,) in rows:
            if nit_val:
                sanctioned.add(normalize_nit(str(nit_val)))

    return sanctioned


def _load_ut_member_rows(
    con: duckdb.DuckDBPyConnection,
    fixtures_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Load UT/Consorcio membership rows from DuckDB stg_ut_members (with optional fixture fallback)."""
    for candidate_table in ("stg_ut_members", "bronze_ut_members", "ut_members"):
        qualified = find_table_qualified(con, candidate_table)
        if not qualified:
            continue
        cols = get_table_columns(con, qualified)
        nit_col = next(
            (c for c in ("nit_miembro_raw", "nit_miembro", "nit_miembro_norm") if c in cols),
            None,
        )
        name_col = next(
            (c for c in ("nombre_miembro", "member_name") if c in cols),
            None,
        )
        pct_col = next(
            (c for c in ("porcentaje_participacion", "participation_pct") if c in cols),
            None,
        )
        if nit_col and name_col and pct_col and "id_contrato" in cols:
            rows = con.execute(
                f"SELECT id_contrato, {nit_col}, {name_col}, {pct_col} FROM {qualified}"
            ).fetchall()
            return [
                {
                    "id_contrato": str(r[0]),
                    "nit_miembro": str(r[1]),
                    "nombre_miembro": str(r[2]),
                    "porcentaje_participacion": to_decimal(r[3], CENT),
                }
                for r in rows
            ]

    # Fallback: read miembros_consorcio_ut from fixtures if stg_ut_members is not in DuckDB
    if fixtures_dir and fixtures_dir.exists():
        members: list[dict[str, Any]] = []
        for fname in ("secop_ii_sample.jsonl", "secop_i_sample.jsonl", "tvec_sample.jsonl"):
            fpath = fixtures_dir / fname
            if not fpath.exists():
                continue
            for line in fpath.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                for m in rec.get("miembros_consorcio_ut", []):
                    members.append(
                        {
                            "id_contrato": str(rec["id_contrato"]),
                            "nit_miembro": str(m["nit_miembro"]),
                            "nombre_miembro": str(m["nombre_miembro"]),
                            "porcentaje_participacion": to_decimal(
                                m["porcentaje_participacion"], CENT
                            ),
                        }
                    )
        return members

    return []


def run_entity_resolution(
    con: duckdb.DuckDBPyConnection,
    fixtures_dir: Path | None = None,
) -> dict[str, int]:
    """Execute full Entity Resolution + UT disaggregation + Graph materialization into DuckDB.

    Reads `gold_contracts`, `stg_ut_members`, and `stg_paco_sanciones` and materializes:
    - `main.gold_resolved_entities`
    - `main.gold_ut_memberships`
    - `main.gold_entity_graph_edges`
    """
    gold_contracts_tbl = find_table_qualified(con, "gold_contracts")
    if not gold_contracts_tbl:
        raise RuntimeError("Table 'gold_contracts' not found in DuckDB connection.")

    contract_rows = con.execute(
        f"""
        SELECT
            id_contrato,
            dataset_version,
            cutoff_date,
            nit_entidad_raw,
            nit_entidad_norm,
            nombre_entidad,
            codigo_divipola,
            departamento,
            municipio,
            nit_contratista_raw,
            nit_contratista_norm,
            nombre_contratista,
            es_consorcio_ut,
            codigo_unspsc,
            sector,
            valor_total,
            tiene_sancion_paco
        FROM {gold_contracts_tbl}
        ORDER BY id_contrato
        """
    ).fetchall()

    if not contract_rows:
        raise RuntimeError("Table 'gold_contracts' contains 0 rows.")

    dataset_version = str(contract_rows[0][1])
    cutoff_date: date = parse_iso_date(contract_rows[0][2])

    sanctioned_nits = _load_sanctioned_nits(con)
    ut_member_rows = _load_ut_member_rows(con, fixtures_dir=fixtures_dir)
    ut_members_by_contract: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in ut_member_rows:
        ut_members_by_contract[m["id_contrato"]].append(m)

    clusters: dict[str, EntityCluster] = {}
    splink_records: list[dict[str, Any]] = []
    seen_splink_pairs: set[tuple[str, str]] = set()
    contract_lookup: dict[str, dict[str, Any]] = {}

    def _get_or_create_cluster(nit_canonical: str, entity_type: str) -> EntityCluster:
        entity_id = make_entity_id(nit_canonical, entity_type)
        if entity_id not in clusters:
            clusters[entity_id] = EntityCluster(
                entity_id=entity_id,
                nit_canonical=nit_canonical,
                entity_type=entity_type,
            )
        elif entity_type == "CONSORTIUM_UT" and clusters[entity_id].entity_type == "SUPPLIER":
            clusters[entity_id].entity_type = "CONSORTIUM_UT"
        return clusters[entity_id]

    # Step 1: Aggregate Buyers, Suppliers, and Consortia from gold_contracts
    contract_edges_acc: dict[tuple[str, str], dict[str, Any]] = {}
    executed_in_edges_acc: dict[tuple[str, str], dict[str, Any]] = {}
    in_sector_edges_acc: dict[tuple[str, str], dict[str, Any]] = {}
    sample_contract_by_entity: dict[str, str] = {}

    for row in contract_rows:
        (
            id_contrato,
            _ds_ver,
            _cutoff,
            nit_ent_raw,
            nit_ent_norm,
            nombre_entidad,
            codigo_divipola,
            departamento,
            municipio,
            nit_con_raw,
            nit_con_norm,
            nombre_contratista,
            es_consorcio_ut,
            codigo_unspsc,
            sector,
            valor_total_raw,
            tiene_sancion_raw,
        ) = row

        id_contrato_s = str(id_contrato)
        codigo_divipola_s = str(codigo_divipola)
        departamento_s = str(departamento)
        municipio_s = str(municipio)
        codigo_unspsc_s = str(codigo_unspsc)
        sector_s = str(sector)
        valor_total = to_decimal(valor_total_raw, CENT)
        buyer_nit = normalize_nit(str(nit_ent_raw or nit_ent_norm))
        supplier_nit = normalize_nit(str(nit_con_raw or nit_con_norm))
        supplier_type = "CONSORTIUM_UT" if bool(es_consorcio_ut) else "SUPPLIER"

        # Buyer cluster
        buyer_cluster = _get_or_create_cluster(buyer_nit, "BUYER")
        buyer_cluster.raw_names[str(nombre_entidad)] += 1
        buyer_cluster.raw_nits.add(str(nit_ent_raw or nit_ent_norm))
        buyer_cluster.total_contratos += 1
        buyer_cluster.valor_total_cop = (buyer_cluster.valor_total_cop + valor_total).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        sample_contract_by_entity.setdefault(buyer_cluster.entity_id, id_contrato_s)

        # Supplier / Consortium cluster
        sup_cluster = _get_or_create_cluster(supplier_nit, supplier_type)
        sup_cluster.raw_names[str(nombre_contratista)] += 1
        sup_cluster.raw_nits.add(str(nit_con_raw or nit_con_norm))
        sup_cluster.total_contratos += 1
        sup_cluster.valor_total_cop = (sup_cluster.valor_total_cop + valor_total).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        if bool(tiene_sancion_raw) or supplier_nit in sanctioned_nits:
            sup_cluster.tiene_sancion_paco = True
        sample_contract_by_entity.setdefault(sup_cluster.entity_id, id_contrato_s)

        # Deduplicated observations for Splink probabilistic linkage verification
        name_norm = normalize_entity_name(str(nombre_contratista))
        splink_key = (supplier_nit, name_norm)
        if splink_key not in seen_splink_pairs:
            seen_splink_pairs.add(splink_key)
            first_tok = name_norm.split(" ", 1)[0] if name_norm else ""
            splink_records.append(
                {
                    "unique_id": len(splink_records) + 1,
                    "nit_canonical": supplier_nit,
                    "name_norm": name_norm,
                    "first_token": first_tok,
                }
            )

        contract_lookup[id_contrato_s] = {
            "buyer_entity_id": buyer_cluster.entity_id,
            "supplier_entity_id": sup_cluster.entity_id,
            "supplier_nit": supplier_nit,
            "es_consorcio_ut": bool(es_consorcio_ut),
            "valor_total": valor_total,
        }

        # Accumulate CONTRACTED_WITH edge
        edge_key = (buyer_cluster.entity_id, sup_cluster.entity_id)
        if edge_key not in contract_edges_acc:
            contract_edges_acc[edge_key] = {
                "weight_count": 0,
                "total_valor_cop": ZERO_COP,
                "sample_contract_id": id_contrato_s,
            }
        contract_edges_acc[edge_key]["weight_count"] += 1
        contract_edges_acc[edge_key]["total_valor_cop"] = (
            contract_edges_acc[edge_key]["total_valor_cop"] + valor_total
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        # Accumulate EXECUTED_IN edge: BUY-<nit> -> MUN-<divipola>
        mun_target_id = f"MUN-{codigo_divipola_s}"
        exec_key = (buyer_cluster.entity_id, mun_target_id)
        if exec_key not in executed_in_edges_acc:
            executed_in_edges_acc[exec_key] = {
                "target_label": f"{municipio_s} ({departamento_s})",
                "weight_count": 0,
                "total_valor_cop": ZERO_COP,
                "sample_contract_id": id_contrato_s,
            }
        executed_in_edges_acc[exec_key]["weight_count"] += 1
        executed_in_edges_acc[exec_key]["total_valor_cop"] = (
            executed_in_edges_acc[exec_key]["total_valor_cop"] + valor_total
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        # Accumulate IN_SECTOR edge: ENT-<nit> -> UNSPSC-<codigo_unspsc>
        unspsc_target_id = f"UNSPSC-{codigo_unspsc_s}"
        sec_key = (sup_cluster.entity_id, unspsc_target_id)
        if sec_key not in in_sector_edges_acc:
            in_sector_edges_acc[sec_key] = {
                "target_label": f"{sector_s} ({codigo_unspsc_s})",
                "weight_count": 0,
                "total_valor_cop": ZERO_COP,
                "sample_contract_id": id_contrato_s,
            }
        in_sector_edges_acc[sec_key]["weight_count"] += 1
        in_sector_edges_acc[sec_key]["total_valor_cop"] = (
            in_sector_edges_acc[sec_key]["total_valor_cop"] + valor_total
        ).quantize(CENT, rounding=ROUND_HALF_UP)

    # Step 2: Disaggregate UT / Consorcio memberships and propagate PACO sanctions
    ut_membership_records: list[dict[str, Any]] = []
    member_edges_acc: dict[tuple[str, str], dict[str, Any]] = {}
    consortium_to_member_nits: dict[str, set[str]] = defaultdict(set)
    ut_member_val_by_entity: dict[str, Decimal] = defaultdict(lambda: ZERO_COP)

    for id_contrato_s, cinfo in sorted(contract_lookup.items()):
        if not cinfo["es_consorcio_ut"]:
            continue
        members = ut_members_by_contract.get(id_contrato_s, [])
        if not members:
            continue

        cons_entity_id = cinfo["supplier_entity_id"]
        cons_cluster = clusters[cons_entity_id]
        valor_total: Decimal = cinfo["valor_total"]

        # Deduplicate per (id_contrato, consortium_entity_id, member_entity_id)
        seen_members: set[str] = set()
        for m in members:
            raw_member_nit = str(m["nit_miembro"])
            member_nit = normalize_nit(raw_member_nit)
            member_cluster = _get_or_create_cluster(member_nit, "SUPPLIER")
            member_cluster.raw_names[str(m["nombre_miembro"])] += 1
            member_cluster.raw_nits.add(raw_member_nit)
            if member_nit in sanctioned_nits:
                member_cluster.tiene_sancion_paco = True

            if member_cluster.entity_id in seen_members:
                continue
            seen_members.add(member_cluster.entity_id)

            pct = to_decimal(m["porcentaje_participacion"], CENT)
            valor_participacion = (valor_total * pct / Decimal("100")).quantize(
                CENT, rounding=ROUND_HALF_UP
            )

            consortium_to_member_nits[cons_entity_id].add(member_nit)

            ut_membership_records.append(
                {
                    "id_contrato": id_contrato_s,
                    "consortium_entity_id": cons_entity_id,
                    "member_entity_id": member_cluster.entity_id,
                    "member_nit_canonical": member_nit,
                    "porcentaje_participacion": pct,
                    "valor_participacion_cop": valor_participacion,
                }
            )

            # Accumulate MEMBER_OF edge
            medge_key = (member_cluster.entity_id, cons_entity_id)
            if medge_key not in member_edges_acc:
                member_edges_acc[medge_key] = {
                    "weight_count": 0,
                    "total_valor_cop": ZERO_COP,
                    "sample_contract_id": id_contrato_s,
                }
            member_edges_acc[medge_key]["weight_count"] += 1
            member_edges_acc[medge_key]["total_valor_cop"] = (
                member_edges_acc[medge_key]["total_valor_cop"] + valor_participacion
            ).quantize(CENT, rounding=ROUND_HALF_UP)
            sample_contract_by_entity.setdefault(member_cluster.entity_id, id_contrato_s)
            ut_member_val_by_entity[member_cluster.entity_id] = (
                ut_member_val_by_entity[member_cluster.entity_id] + valor_participacion
            ).quantize(CENT, rounding=ROUND_HALF_UP)

        # Propagate PACO sanction from any disaggregated member to the consortium
        if any(mnit in sanctioned_nits for mnit in consortium_to_member_nits[cons_entity_id]):
            cons_cluster.tiene_sancion_paco = True

    # Step 3: Run Splink probabilistic linkage verification & finalize canonical entities
    splink_probs = _compute_splink_cluster_probabilities(splink_records)

    resolved_entities_rows: list[tuple[Any, ...]] = []
    canonical_name_by_id: dict[str, str] = {}

    for entity_id in sorted(clusters.keys()):
        cl_obj = clusters[entity_id]
        canonical_name = _choose_canonical_name(cl_obj.raw_names)
        canonical_name_by_id[entity_id] = canonical_name
        aliases = sorted(cl_obj.raw_names.keys())
        raw_nits = sorted(cl_obj.raw_nits)
        dv_valido = _compute_dv_valido(cl_obj.nit_canonical, cl_obj.raw_nits)
        confidence = _compute_cluster_confidence(
            canonical_name=canonical_name,
            aliases=aliases,
            splink_prob=splink_probs.get(cl_obj.nit_canonical),
        )
        cl_obj.cluster_confidence = confidence

        lineage_hash = sha256_hex(
            entity_id,
            cl_obj.nit_canonical,
            canonical_name,
            cl_obj.entity_type,
            cl_obj.total_contratos,
            fmt_decimal(cl_obj.valor_total_cop),
            cl_obj.tiene_sancion_paco,
            dataset_version,
            cutoff_date.isoformat(),
        )

        resolved_entities_rows.append(
            (
                entity_id,
                cl_obj.nit_canonical,
                dv_valido,
                canonical_name,
                cl_obj.entity_type,
                json.dumps(aliases, ensure_ascii=False),
                json.dumps(raw_nits, ensure_ascii=False),
                int(cl_obj.total_contratos),
                cl_obj.valor_total_cop,
                bool(cl_obj.tiene_sancion_paco),
                confidence,
                dataset_version,
                cutoff_date,
                lineage_hash,
            )
        )

    # Step 4: Finalize UT memberships with canonical names
    final_ut_rows: list[tuple[Any, ...]] = []
    for rec in sorted(
        ut_membership_records,
        key=lambda r: (r["id_contrato"], r["consortium_entity_id"], r["member_entity_id"]),
    ):
        final_ut_rows.append(
            (
                rec["id_contrato"],
                rec["consortium_entity_id"],
                canonical_name_by_id[rec["consortium_entity_id"]],
                rec["member_entity_id"],
                rec["member_nit_canonical"],
                canonical_name_by_id[rec["member_entity_id"]],
                rec["porcentaje_participacion"],
                rec["valor_participacion_cop"],
                dataset_version,
                cutoff_date,
            )
        )

    # Step 5: Finalize entity graph edges
    final_edge_rows: list[tuple[Any, ...]] = []
    for (src_id, tgt_id), acc in sorted(contract_edges_acc.items()):
        edge_id = f"EDGE-{sha256_hex(src_id, 'CONTRACTED_WITH', tgt_id)[:16].upper()}"
        final_edge_rows.append(
            (
                edge_id,
                src_id,
                canonical_name_by_id[src_id],
                clusters[src_id].entity_type,
                tgt_id,
                canonical_name_by_id[tgt_id],
                clusters[tgt_id].entity_type,
                "CONTRACTED_WITH",
                int(acc["weight_count"]),
                acc["total_valor_cop"],
                acc["sample_contract_id"],
            )
        )

    for (src_id, tgt_id), acc in sorted(member_edges_acc.items()):
        edge_id = f"EDGE-{sha256_hex(src_id, 'MEMBER_OF', tgt_id)[:16].upper()}"
        final_edge_rows.append(
            (
                edge_id,
                src_id,
                canonical_name_by_id[src_id],
                clusters[src_id].entity_type,
                tgt_id,
                canonical_name_by_id[tgt_id],
                clusters[tgt_id].entity_type,
                "MEMBER_OF",
                int(acc["weight_count"]),
                acc["total_valor_cop"],
                acc["sample_contract_id"],
            )
        )

    # TED Open Data Service Contract Graph edges: EXECUTED_IN, IN_SECTOR, HAS_SANCTION
    for (src_id, tgt_id), acc in sorted(executed_in_edges_acc.items()):
        edge_id = f"EDGE-{sha256_hex(src_id, 'EXECUTED_IN', tgt_id)[:16].upper()}"
        final_edge_rows.append(
            (
                edge_id,
                src_id,
                canonical_name_by_id[src_id],
                "BUYER",
                tgt_id,
                acc["target_label"],
                "MUNICIPALITY",
                "EXECUTED_IN",
                int(acc["weight_count"]),
                acc["total_valor_cop"],
                acc["sample_contract_id"],
            )
        )

    for (src_id, tgt_id), acc in sorted(in_sector_edges_acc.items()):
        edge_id = f"EDGE-{sha256_hex(src_id, 'IN_SECTOR', tgt_id)[:16].upper()}"
        final_edge_rows.append(
            (
                edge_id,
                src_id,
                canonical_name_by_id[src_id],
                clusters[src_id].entity_type,
                tgt_id,
                acc["target_label"],
                "UNSPSC_SECTOR",
                "IN_SECTOR",
                int(acc["weight_count"]),
                acc["total_valor_cop"],
                acc["sample_contract_id"],
            )
        )

    for entity_id in sorted(clusters.keys()):
        cl_obj = clusters[entity_id]
        if not cl_obj.tiene_sancion_paco or cl_obj.entity_type not in ("SUPPLIER", "CONSORTIUM_UT"):
            continue
        tgt_id = f"PACO-{cl_obj.nit_canonical}"
        edge_id = f"EDGE-{sha256_hex(entity_id, 'HAS_SANCTION', tgt_id)[:16].upper()}"
        sanction_valor = (
            cl_obj.valor_total_cop
            if cl_obj.total_contratos > 0
            else ut_member_val_by_entity.get(entity_id, ZERO_COP)
        )
        final_edge_rows.append(
            (
                edge_id,
                entity_id,
                canonical_name_by_id[entity_id],
                cl_obj.entity_type,
                tgt_id,
                "Sanción Vigente PACO/SIRI",
                "PACO_SANCTION",
                "HAS_SANCTION",
                max(1, int(cl_obj.total_contratos)),
                sanction_valor,
                sample_contract_by_entity.get(entity_id, tgt_id),
            )
        )

    # Step 6: Materialize exact contract tables in DuckDB
    con.execute("DROP TABLE IF EXISTS main.gold_resolved_entities")
    con.execute(
        """
        CREATE TABLE main.gold_resolved_entities (
            entity_id VARCHAR PRIMARY KEY,
            nit_canonical VARCHAR NOT NULL,
            dv_valido BOOLEAN NOT NULL,
            canonical_name VARCHAR NOT NULL,
            entity_type VARCHAR NOT NULL,
            aliases_json VARCHAR NOT NULL,
            raw_nits_json VARCHAR NOT NULL,
            total_contratos INTEGER NOT NULL,
            valor_total_cop DECIMAL(18,2) NOT NULL,
            tiene_sancion_paco BOOLEAN NOT NULL,
            cluster_confidence DECIMAL(5,4) NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL,
            lineage_hash VARCHAR NOT NULL
        )
        """
    )
    con.executemany(
        """
        INSERT INTO main.gold_resolved_entities VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        resolved_entities_rows,
    )

    con.execute("DROP TABLE IF EXISTS main.gold_ut_memberships")
    con.execute(
        """
        CREATE TABLE main.gold_ut_memberships (
            id_contrato VARCHAR NOT NULL,
            consortium_entity_id VARCHAR NOT NULL,
            consortium_name VARCHAR NOT NULL,
            member_entity_id VARCHAR NOT NULL,
            member_nit_canonical VARCHAR NOT NULL,
            member_name VARCHAR NOT NULL,
            porcentaje_participacion DECIMAL(6,2) NOT NULL,
            valor_participacion_cop DECIMAL(18,2) NOT NULL,
            dataset_version VARCHAR NOT NULL,
            cutoff_date DATE NOT NULL,
            PRIMARY KEY (id_contrato, consortium_entity_id, member_entity_id)
        )
        """
    )
    if final_ut_rows:
        con.executemany(
            """
            INSERT INTO main.gold_ut_memberships VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            final_ut_rows,
        )

    con.execute("DROP TABLE IF EXISTS main.gold_entity_graph_edges")
    con.execute(
        """
        CREATE TABLE main.gold_entity_graph_edges (
            edge_id VARCHAR PRIMARY KEY,
            source_id VARCHAR NOT NULL,
            source_label VARCHAR NOT NULL,
            source_type VARCHAR NOT NULL,
            target_id VARCHAR NOT NULL,
            target_label VARCHAR NOT NULL,
            target_type VARCHAR NOT NULL,
            relation_type VARCHAR NOT NULL,
            weight_count INTEGER NOT NULL,
            total_valor_cop DECIMAL(18,2) NOT NULL,
            sample_contract_id VARCHAR NOT NULL
        )
        """
    )
    if final_edge_rows:
        con.executemany(
            """
            INSERT INTO main.gold_entity_graph_edges VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            final_edge_rows,
        )

    return {
        "gold_resolved_entities": len(resolved_entities_rows),
        "gold_ut_memberships": len(final_ut_rows),
        "gold_entity_graph_edges": len(final_edge_rows),
    }
