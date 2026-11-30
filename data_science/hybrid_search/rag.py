"""Deterministic Grounded Forensic RAG engine with zero-hallucination verification gate.

Every answer:
1. Retrieves candidates via HybridSearchEngine + structured DuckDB SQL filters.
2. Enforces a strict anti-hallucination gate (semantic threshold + content-token overlap +
   explicit territory verification) that returns `grounded=False` and `citations=[]` when
   no verifiable evidence exists in the active dataset cut.
3. Re-fetches and verifies every cited `id_contrato` and exact `DECIMAL(18,2)` amount
   (`valor_total`, `valor_adiciones`) directly against DuckDB `gold_contracts` before returning.
"""

from __future__ import annotations

import re
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from data_science.common import (
    CENT,
    ZERO_COP,
    find_table_qualified,
    fmt_decimal,
    normalize_text,
    parse_iso_date,
    to_decimal,
)
from data_science.hybrid_search.index import HybridSearchEngine

MIN_SEMANTIC_THRESHOLD = 0.14
MIN_CONTENT_OVERLAP = 0.25
RELATIVE_SCORE_CUTOFF = 0.62

# Patterns to detect explicit territorial references (e.g. "departamento de Amazonas", "Gobernación de Marte")
TERRITORY_PATTERNS = (
    re.compile(r"\bdepartamento\s+de\s+([a-z\s]+?)(?:\?|$|\ben\b|\bcon\b|\bpor\b)", re.IGNORECASE),
    re.compile(r"\bgobernacion\s+de\s+([a-z\s]+?)(?:\?|$|\ben\b|\bcon\b|\bpor\b|\b19\d\d\b|\b20\d\d\b)", re.IGNORECASE),
)

# Keyword hints to infer rule intent for sharper forensic ranking
RULE_HINT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "RF-001": ("fraccionamiento", "fraccionado"),
    "RF-002": ("adiciones", "adicion", "sobrecosto", "50%"),
    "RF-003": ("unico oferente", "oferente unico", "unico proponente"),
    "RF-004": ("paco", "siri", "sancion", "inhabilidad", "recien constituida"),
    "RF-005": ("atipico", "atipica", "outlier", "supercomputo", "extraordinario"),
}


def _detect_absent_territory(question: str, available_departments: set[str]) -> str | None:
    """Detect if the question explicitly names a department/territory absent from DuckDB."""
    norm_q = normalize_text(question)
    for pattern in TERRITORY_PATTERNS:
        match = pattern.search(norm_q)
        if not match:
            continue
        named = match.group(1).strip()
        if not named or len(named) < 3:
            continue
        if not any(named in dep or dep in named for dep in available_departments):
            return named
    return None


def _detect_rule_hint(question: str) -> str | None:
    norm_q = normalize_text(question)
    for rule_id, keywords in RULE_HINT_KEYWORDS.items():
        if any(kw in norm_q for kw in keywords):
            return rule_id
    return None


def _verify_and_fetch_citations(
    con: duckdb.DuckDBPyConnection,
    ordered_contract_ids: list[str],
) -> list[dict[str, Any]]:
    """Re-query DuckDB Gold directly to verify existence and exact DECIMAL(18,2) amounts."""
    if not ordered_contract_ids:
        return []

    placeholders = ", ".join(["?"] * len(ordered_contract_ids))
    rows = con.execute(
        f"""
        SELECT
            id_contrato,
            nombre_entidad,
            nombre_contratista,
            municipio,
            departamento,
            modalidad_contratacion,
            objeto_contrato,
            valor_contrato,
            valor_adiciones,
            valor_total,
            dataset_version,
            cutoff_date,
            lineage_hash
        FROM gold_contracts
        WHERE id_contrato IN ({placeholders})
        """,
        ordered_contract_ids,
    ).fetchall()

    row_by_id = {str(r[0]): r for r in rows}

    has_red_flags = find_table_qualified(con, "gold_red_flags") is not None
    flags_by_id: dict[str, list[dict[str, str]]] = {}
    if has_red_flags:
        frows = con.execute(
            f"""
            SELECT id_contrato, rule_id, rule_name, legal_basis, severity, explanation
            FROM main.gold_red_flags
            WHERE id_contrato IN ({placeholders})
            ORDER BY id_contrato, rule_id
            """,
            ordered_contract_ids,
        ).fetchall()
        for cid, rid, rname, lbasis, sev, expl in frows:
            flags_by_id.setdefault(str(cid), []).append(
                {
                    "rule_id": str(rid),
                    "rule_name": str(rname),
                    "legal_basis": str(lbasis),
                    "severity": str(sev),
                    "explanation": str(expl),
                }
            )

    verified_records: list[dict[str, Any]] = []
    for cid in ordered_contract_ids:
        if cid not in row_by_id:
            continue
        r = row_by_id[cid]
        c_flags = flags_by_id.get(cid, [])
        verified_records.append(
            {
                "id_contrato": str(r[0]),
                "nombre_entidad": str(r[1]),
                "nombre_contratista": str(r[2]),
                "municipio": str(r[3]),
                "departamento": str(r[4]),
                "modalidad_contratacion": str(r[5]),
                "objeto_contrato": str(r[6]),
                "valor_contrato": fmt_decimal(r[7]),
                "valor_adiciones": fmt_decimal(r[8]),
                "valor_total": fmt_decimal(r[9]),
                "dataset_version": str(r[10]),
                "cutoff_date": parse_iso_date(r[11]).isoformat(),
                "lineage_hash": str(r[12]),
                "red_flag_rules": sorted({f["rule_id"] for f in c_flags}),
                "red_flag_details": c_flags,
            }
        )
    return verified_records


def answer_forensic_question(
    question: str,
    *,
    db_path: Path | str | None = None,
    con: duckdb.DuckDBPyConnection | None = None,
    engine: HybridSearchEngine | None = None,
    index_path: Path | str | None = None,
    departamento: str | None = None,
    codigo_unspsc: str | None = None,
    only_flagged: bool = False,
    top_k: int = 5,
) -> dict[str, Any]:
    """Answer a Spanish forensic procurement question grounded strictly in DuckDB Gold."""
    t0 = time.perf_counter()

    close_con = False
    if con is None:
        if db_path is None:
            raise ValueError("Either `con` or `db_path` must be provided.")
        con = duckdb.connect(str(db_path), read_only=True)
        close_con = True

    try:
        if engine is None:
            if db_path is not None and index_path is not None:
                engine = HybridSearchEngine.load_or_build(db_path=db_path, index_path=index_path)
            else:
                engine = HybridSearchEngine.build_from_connection(con)

        dataset_version = engine.dataset_version
        cutoff_date = engine.cutoff_date

        def _refuse(reason: str) -> dict[str, Any]:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "question": question,
                "grounded": False,
                "refusal_reason": reason,
                "answer": (
                    f"Rechazo seguro sin evidencia verificable: {reason} "
                    f"(corte activo: {dataset_version}, fecha de corte: {cutoff_date}). "
                    "No se generan contratos ni montos sin respaldo directo en DuckDB Gold."
                ),
                "citations": [],
                "latency_ms": latency_ms,
                "dataset_version": dataset_version,
                "cutoff_date": cutoff_date,
            }

        # Gate 1: Reject explicit requests for territories absent from the active dataset
        if not departamento:
            absent_territory = _detect_absent_territory(question, engine.available_departments)
            if absent_territory is not None:
                return _refuse(
                    f"El territorio consultado ('{absent_territory}') no existe en el corte activo de DuckDB Gold."
                )

        # Run Hybrid Search with structured DuckDB SQL filters
        search_res = engine.search(
            question,
            con=con,
            departamento=departamento,
            codigo_unspsc=codigo_unspsc,
            only_flagged=only_flagged,
            top_k=max(10, top_k),
        )
        raw_hits = search_res["hits"]

        if not raw_hits:
            return _refuse(
                "Los filtros estructurados en DuckDB Gold no arrojaron ningún contrato candidato."
            )

        # Optional rule-intent alignment: if question asks for a specific rule (e.g. RF-001/RF-002/RF-003),
        # prefer hits carrying that rule when present among strong matches.
        rule_hint = _detect_rule_hint(question)

        # Gate 2: Semantic relevance & distinctive content-token overlap threshold
        qualified_hits = [
            h
            for h in raw_hits
            if h["semantic_score"] >= MIN_SEMANTIC_THRESHOLD
            and h.get("matched_tokens", 0) >= 1
            and h.get("content_overlap", 0.0) >= MIN_CONTENT_OVERLAP
        ]

        if not qualified_hits:
            return _refuse(
                "Ningún contrato del corte activo supera el umbral mínimo de similitud semántica "
                "y coincidencia léxica verificable para sustentar la respuesta."
            )

        if rule_hint:
            rule_matched = [
                h
                for h in qualified_hits
                if rule_hint in engine.doc_metadata[h["id_contrato"]].get("red_flag_rules", [])
            ]
            if rule_matched:
                qualified_hits = rule_matched

        # Prune weak trailing noise relative to top hit
        top_score = qualified_hits[0]["score"]
        selected_hits = [
            h
            for h in qualified_hits
            if h["score"] >= top_score * RELATIVE_SCORE_CUTOFF
        ][:top_k]

        # Gate 3: Direct DuckDB verification of every contract ID and exact DECIMAL(18,2) amount
        verified = _verify_and_fetch_citations(con, [h["id_contrato"] for h in selected_hits])
        if not verified:
            return _refuse("No fue posible verificar los contratos candidatos en gold_contracts.")

        # Build exact-Decimal Spanish forensic audit summary
        total_sum = sum((to_decimal(v["valor_total"], CENT) for v in verified), ZERO_COP)
        lines: list[str] = [
            (
                f"Hallazgo forense verificado en DuckDB Gold (corte {dataset_version}, "
                f"fecha de corte {cutoff_date}): se identificaron {len(verified)} contrato(s) "
                f"por un valor total acumulado de {fmt_decimal(total_sum)} COP."
            )
        ]

        citations: list[dict[str, Any]] = []
        for idx, rec in enumerate(verified, start=1):
            rules_str = (
                ", ".join(rec["red_flag_rules"]) if rec["red_flag_rules"] else "Sin alertas activas"
            )
            lines.append(
                f"{idx}. Contrato {rec['id_contrato']} | Entidad: {rec['nombre_entidad']} "
                f"({rec['municipio']}, {rec['departamento']}) | Contratista: {rec['nombre_contratista']} | "
                f"Objeto: {rec['objeto_contrato']} | Valor total: {rec['valor_total']} COP "
                f"(adiciones: {rec['valor_adiciones']} COP) | Alertas: [{rules_str}] | "
                f"Linaje: {rec['lineage_hash'][:16]}."
            )
            citations.append(
                {
                    "id_contrato": rec["id_contrato"],
                    "nombre_entidad": rec["nombre_entidad"],
                    "nombre_contratista": rec["nombre_contratista"],
                    "valor_total": rec["valor_total"],
                    "valor_adiciones": rec["valor_adiciones"],
                    "dataset_version": rec["dataset_version"],
                    "cutoff_date": rec["cutoff_date"],
                    "lineage_hash": rec["lineage_hash"],
                    "red_flag_rules": rec["red_flag_rules"],
                }
            )

        answer_text = "\n".join(lines)

        # Post-synthesis integrity check: confirm every citation's exact decimal values exist in DuckDB
        for cit in citations:
            db_check = con.execute(
                "SELECT valor_total, valor_adiciones FROM gold_contracts WHERE id_contrato = ?",
                [cit["id_contrato"]],
            ).fetchone()
            if db_check is None:
                return _refuse(f"Fallo de verificación post-síntesis para {cit['id_contrato']}.")
            if (
                to_decimal(db_check[0], CENT) != Decimal(cit["valor_total"])
                or to_decimal(db_check[1], CENT) != Decimal(cit["valor_adiciones"])
            ):
                return _refuse(f"Discrepancia decimal detectada para {cit['id_contrato']}.")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "question": question,
            "grounded": True,
            "refusal_reason": None,
            "answer": answer_text,
            "citations": citations,
            "latency_ms": latency_ms,
            "dataset_version": dataset_version,
            "cutoff_date": cutoff_date,
        }
    finally:
        if close_con:
            con.close()
