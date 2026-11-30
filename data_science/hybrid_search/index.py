"""Hybrid Search Engine combining TF-IDF + TruncatedSVD semantic vectors with DuckDB SQL filters.

Supports exact Decimal monetary filtering (`min_valor`, `max_valor`), string identifier filters
(`codigo_divipola`, `codigo_unspsc`), department/modality filters, `only_flagged`, and fast
persistence via joblib (`<data_dir>/hybrid_index.joblib`).
"""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import joblib
import numpy as np
from rapidfuzz import fuzz
from scipy import sparse
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from data_science.common import (
    CENT,
    find_table_qualified,
    fmt_decimal,
    normalize_text,
    parse_iso_date,
    to_decimal,
)

# Standard Spanish stopwords (accent-folded) for TF-IDF vectorization
SPANISH_STOPWORDS: list[str] = sorted(
    {
        "a",
        "al",
        "algo",
        "algunos",
        "ante",
        "antes",
        "como",
        "con",
        "contra",
        "cual",
        "cuales",
        "cuando",
        "cuanta",
        "cuantas",
        "cuanto",
        "cuantos",
        "de",
        "del",
        "desde",
        "donde",
        "durante",
        "e",
        "el",
        "ella",
        "ellas",
        "ellos",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "esas",
        "ese",
        "eso",
        "esos",
        "esta",
        "estas",
        "este",
        "esto",
        "estos",
        "fue",
        "fueron",
        "ha",
        "han",
        "hasta",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "me",
        "mi",
        "muy",
        "nada",
        "ni",
        "no",
        "nos",
        "o",
        "otra",
        "otras",
        "otro",
        "otros",
        "para",
        "pero",
        "por",
        "porque",
        "que",
        "quien",
        "quienes",
        "se",
        "si",
        "sin",
        "sobre",
        "son",
        "su",
        "sus",
        "tambien",
        "tanto",
        "todo",
        "todos",
        "un",
        "una",
        "unas",
        "uno",
        "unos",
        "y",
        "ya",
        "yo",
    }
)

# Generic procurement framing words excluded when measuring distinctive content overlap
GENERIC_QUERY_WORDS: frozenset[str] = frozenset(
    SPANISH_STOPWORDS
    + [
        "alcaldia",
        "alerta",
        "alertas",
        "alto",
        "contrato",
        "contratos",
        "contratacion",
        "departamento",
        "ejecuto",
        "entidad",
        "entidades",
        "firmo",
        "firmaron",
        "gasto",
        "gobernacion",
        "licitacion",
        "licitaciones",
        "mayor",
        "municipio",
        "presenta",
        "presentan",
        "proceso",
        "procesos",
        "secretaria",
        "superiores",
        "tiene",
        "tienen",
        "tuvo",
        "tuvieron",
        "valor",
        "vigente",
        "vigentes",
    ]
)

RISK_INTENT_TOKENS: frozenset[str] = frozenset(
    {
        "adicion",
        "adiciones",
        "alerta",
        "alertas",
        "atipico",
        "atipica",
        "fraccionamiento",
        "fraccionado",
        "inhabilidad",
        "inhabilitado",
        "oferente",
        "outlier",
        "paco",
        "riesgo",
        "sancion",
        "sancionado",
        "siri",
        "sobrecosto",
        "unico",
    }
)


def extract_distinctive_tokens(text: str) -> list[str]:
    """Extract accent-folded distinctive content tokens (excluding stopwords & generic framing)."""
    norm = normalize_text(text)
    tokens = [tok for tok in norm.split() if len(tok) >= 2 and tok not in GENERIC_QUERY_WORDS]
    return tokens


def compute_content_overlap(query_tokens: list[str], doc_tokens: set[str]) -> tuple[int, float]:
    """Count query content tokens supported in a document via exact, stem prefix, or fuzzy match."""
    if not query_tokens:
        return 0, 0.0
    matched = 0
    for qtok in query_tokens:
        if qtok in doc_tokens:
            matched += 1
            continue
        # Prefix/stem match for Spanish inflection (e.g. fraccionamiento <-> fraccionado, adicion <-> adiciones)
        prefix_len = min(len(qtok), 6) if len(qtok) >= 6 else len(qtok)
        if len(qtok) >= 5 and any(dt.startswith(qtok[:prefix_len]) for dt in doc_tokens):
            matched += 1
            continue
        if len(qtok) >= 6 and any(
            fuzz.ratio(qtok, dt) >= 84.0 for dt in doc_tokens if abs(len(dt) - len(qtok)) <= 3
        ):
            matched += 1
    return matched, float(matched) / float(len(query_tokens))


class HybridSearchEngine:
    """In-memory hybrid semantic + DuckDB SQL search index over SECOP Gold contracts."""

    def __init__(
        self,
        *,
        contract_ids: list[str],
        doc_texts: list[str],
        doc_tokens: list[set[str]],
        doc_metadata: dict[str, dict[str, Any]],
        word_vectorizer: TfidfVectorizer,
        char_vectorizer: TfidfVectorizer,
        word_matrix: sparse.csr_matrix,
        char_matrix: sparse.csr_matrix,
        svd: TruncatedSVD | None,
        dense_matrix: np.ndarray | None,
        dataset_version: str,
        cutoff_date: str,
        available_departments: set[str],
    ) -> None:
        self.contract_ids = contract_ids
        self.id_to_idx = {cid: idx for idx, cid in enumerate(contract_ids)}
        self.doc_texts = doc_texts
        self.doc_tokens = doc_tokens
        self.doc_metadata = doc_metadata
        self.word_vectorizer = word_vectorizer
        self.char_vectorizer = char_vectorizer
        self.word_matrix = word_matrix
        self.char_matrix = char_matrix
        self.svd = svd
        self.dense_matrix = dense_matrix
        self.dataset_version = dataset_version
        self.cutoff_date = cutoff_date
        self.available_departments = available_departments

    @classmethod
    def build_from_connection(cls, con: duckdb.DuckDBPyConnection) -> HybridSearchEngine:
        """Build the TF-IDF + TruncatedSVD hybrid index directly from DuckDB Gold tables."""
        has_red_flags = find_table_qualified(con, "gold_red_flags") is not None
        has_ut = find_table_qualified(con, "gold_ut_memberships") is not None

        flags_by_contract: dict[str, list[tuple[str, str, str]]] = {}
        if has_red_flags:
            for cid, rid, rname, expl in con.execute(
                "SELECT id_contrato, rule_id, rule_name, explanation FROM main.gold_red_flags"
            ).fetchall():
                flags_by_contract.setdefault(str(cid), []).append(
                    (str(rid), str(rname), str(expl))
                )

        ut_by_contract: dict[str, list[str]] = {}
        if has_ut:
            for cid, mname in con.execute(
                "SELECT id_contrato, member_name FROM main.gold_ut_memberships"
            ).fetchall():
                ut_by_contract.setdefault(str(cid), []).append(str(mname))

        rows = con.execute(
            """
            SELECT
                id_contrato,
                nombre_entidad,
                nombre_contratista,
                codigo_divipola,
                departamento,
                municipio,
                codigo_unspsc,
                descripcion_unspsc,
                sector,
                modalidad_contratacion,
                tipo_contrato,
                objeto_contrato,
                valor_total,
                valor_adiciones,
                dataset_version,
                cutoff_date,
                lineage_hash
            FROM gold_contracts
            ORDER BY id_contrato
            """
        ).fetchall()

        if not rows:
            raise RuntimeError("Cannot build HybridSearchEngine: gold_contracts is empty.")

        contract_ids: list[str] = []
        doc_texts: list[str] = []
        doc_tokens: list[set[str]] = []
        doc_metadata: dict[str, dict[str, Any]] = {}
        available_departments: set[str] = set()

        dataset_version = str(rows[0][14])
        cutoff_date = parse_iso_date(rows[0][15]).isoformat()

        for row in rows:
            (
                id_contrato,
                nombre_entidad,
                nombre_contratista,
                codigo_divipola,
                departamento,
                municipio,
                codigo_unspsc,
                descripcion_unspsc,
                sector,
                modalidad,
                tipo_contrato,
                objeto_contrato,
                valor_total,
                valor_adiciones,
                ds_ver,
                c_date,
                lineage_hash,
            ) = row

            cid = str(id_contrato)
            c_flags = flags_by_contract.get(cid, [])
            ut_names = ut_by_contract.get(cid, [])
            flag_text = " ".join(f"{rid} {rname} {expl}" for rid, rname, expl in c_flags)
            ut_text = " ".join(ut_names)

            raw_doc = " ".join(
                [
                    str(objeto_contrato),
                    str(nombre_entidad),
                    str(nombre_contratista),
                    str(departamento),
                    str(municipio),
                    str(descripcion_unspsc or ""),
                    str(sector or ""),
                    str(modalidad),
                    str(tipo_contrato),
                    flag_text,
                    ut_text,
                ]
            )
            norm_doc = normalize_text(raw_doc)
            contract_ids.append(cid)
            doc_texts.append(norm_doc)
            doc_tokens.append(set(norm_doc.split()))
            available_departments.add(normalize_text(str(departamento)))

            doc_metadata[cid] = {
                "id_contrato": cid,
                "nombre_entidad": str(nombre_entidad),
                "nombre_contratista": str(nombre_contratista),
                "codigo_divipola": str(codigo_divipola),
                "departamento": str(departamento),
                "municipio": str(municipio),
                "codigo_unspsc": str(codigo_unspsc),
                "modalidad_contratacion": str(modalidad),
                "objeto_contrato": str(objeto_contrato),
                "valor_total": fmt_decimal(valor_total),
                "valor_adiciones": fmt_decimal(valor_adiciones),
                "flags_count": len(c_flags),
                "red_flag_rules": sorted({rid for rid, _, _ in c_flags}),
                "dataset_version": str(ds_ver),
                "cutoff_date": parse_iso_date(c_date).isoformat(),
                "lineage_hash": str(lineage_hash),
            }

        word_vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            sublinear_tf=True,
            stop_words=SPANISH_STOPWORDS,
            min_df=1,
        )
        word_matrix = word_vectorizer.fit_transform(doc_texts)

        # Strip stopwords before char_wb n-gram vectorization so function words don't inflate similarity
        content_docs = [
            " ".join(t for t in dt.split() if t not in SPANISH_STOPWORDS) or dt
            for dt in doc_texts
        ]
        char_vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(3, 5),
            sublinear_tf=True,
            min_df=1,
        )
        char_matrix = char_vectorizer.fit_transform(content_docs)

        stacked = sparse.hstack([word_matrix, char_matrix], format="csr")
        max_components = min(64, stacked.shape[0] - 1, stacked.shape[1] - 1)
        svd: TruncatedSVD | None = None
        dense_matrix: np.ndarray | None = None
        if max_components >= 2:
            svd = TruncatedSVD(n_components=max_components, random_state=42)
            dense_raw = svd.fit_transform(stacked)
            dense_matrix = normalize(dense_raw, norm="l2")

        return cls(
            contract_ids=contract_ids,
            doc_texts=doc_texts,
            doc_tokens=doc_tokens,
            doc_metadata=doc_metadata,
            word_vectorizer=word_vectorizer,
            char_vectorizer=char_vectorizer,
            word_matrix=word_matrix,
            char_matrix=char_matrix,
            svd=svd,
            dense_matrix=dense_matrix,
            dataset_version=dataset_version,
            cutoff_date=cutoff_date,
            available_departments=available_departments,
        )

    @classmethod
    def build_from_duckdb(cls, db_path: Path | str) -> HybridSearchEngine:
        """Open DuckDB read-only and build the hybrid search index."""
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            return cls.build_from_connection(con)
        finally:
            con.close()

    def save(self, index_path: Path | str) -> Path:
        """Persist hybrid search index artifact via joblib."""
        out_path = Path(index_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, out_path, compress=3)
        return out_path

    @classmethod
    def load(cls, index_path: Path | str) -> HybridSearchEngine:
        """Load persisted hybrid search index artifact from disk."""
        obj = joblib.load(Path(index_path))
        if not isinstance(obj, cls):
            raise TypeError(f"Expected HybridSearchEngine artifact, got {type(obj).__name__}")
        return obj

    @classmethod
    def load_or_build(
        cls,
        db_path: Path | str,
        index_path: Path | str | None = None,
    ) -> HybridSearchEngine:
        """Load persisted index if newer than DuckDB file, else rebuild on demand."""
        db_p = Path(db_path)
        if index_path is not None:
            idx_p = Path(index_path)
            if idx_p.exists() and db_p.exists() and idx_p.stat().st_mtime >= db_p.stat().st_mtime:
                return cls.load(idx_p)
        return cls.build_from_duckdb(db_p)

    def _filter_candidates_sql(
        self,
        con: duckdb.DuckDBPyConnection,
        *,
        departamento: str | None = None,
        codigo_divipola: str | None = None,
        codigo_unspsc: str | None = None,
        modalidad: str | None = None,
        min_valor: Decimal | str | None = None,
        max_valor: Decimal | str | None = None,
        only_flagged: bool = False,
    ) -> list[str]:
        """Filter candidate `id_contrato` list using parameterized DuckDB SQL."""
        has_red_flags = find_table_qualified(con, "gold_red_flags") is not None
        where_clauses: list[str] = []
        params: list[Any] = []

        if codigo_divipola:
            where_clauses.append("c.codigo_divipola = ?")
            params.append(str(codigo_divipola).strip())

        if codigo_unspsc:
            clean_unspsc = str(codigo_unspsc).strip()
            where_clauses.append("c.codigo_unspsc LIKE ?")
            params.append(f"{clean_unspsc}%")

        if min_valor is not None and str(min_valor).strip() != "":
            min_dec = to_decimal(min_valor, CENT)
            where_clauses.append("c.valor_total >= CAST(? AS DECIMAL(18,2))")
            params.append(fmt_decimal(min_dec))

        if max_valor is not None and str(max_valor).strip() != "":
            max_dec = to_decimal(max_valor, CENT)
            where_clauses.append("c.valor_total <= CAST(? AS DECIMAL(18,2))")
            params.append(fmt_decimal(max_dec))

        if only_flagged:
            if has_red_flags:
                where_clauses.append(
                    "EXISTS (SELECT 1 FROM main.gold_red_flags rf WHERE rf.id_contrato = c.id_contrato)"
                )
            else:
                return []

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        rows = con.execute(
            f"""
            SELECT c.id_contrato, c.departamento, c.modalidad_contratacion
            FROM gold_contracts c
            {where_sql}
            ORDER BY c.id_contrato
            """,
            params,
        ).fetchall()

        dep_norm = normalize_text(departamento) if departamento else None
        mod_norm = normalize_text(modalidad) if modalidad else None

        candidate_ids: list[str] = []
        for cid, dep_val, mod_val in rows:
            if dep_norm:
                row_dep = normalize_text(str(dep_val))
                if row_dep != dep_norm and dep_norm not in row_dep:
                    continue
            if mod_norm:
                row_mod = normalize_text(str(mod_val))
                if row_mod != mod_norm and mod_norm not in row_mod:
                    continue
            cid_str = str(cid)
            if cid_str in self.id_to_idx:
                candidate_ids.append(cid_str)
        return candidate_ids

    def search(
        self,
        query: str,
        *,
        db_path: Path | str | None = None,
        con: duckdb.DuckDBPyConnection | None = None,
        departamento: str | None = None,
        codigo_divipola: str | None = None,
        codigo_unspsc: str | None = None,
        modalidad: str | None = None,
        min_valor: Decimal | str | None = None,
        max_valor: Decimal | str | None = None,
        only_flagged: bool = False,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Execute hybrid semantic + structured DuckDB SQL search."""
        t0 = time.perf_counter()
        close_con = False
        if con is None:
            if db_path is None:
                raise ValueError("Either `con` or `db_path` must be supplied to search().")
            con = duckdb.connect(str(db_path), read_only=True)
            close_con = True

        try:
            candidate_ids = self._filter_candidates_sql(
                con,
                departamento=departamento,
                codigo_divipola=codigo_divipola,
                codigo_unspsc=codigo_unspsc,
                modalidad=modalidad,
                min_valor=min_valor,
                max_valor=max_valor,
                only_flagged=only_flagged,
            )
        finally:
            if close_con:
                con.close()

        total_candidates = len(candidate_ids)
        if total_candidates == 0:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "query": query,
                "total_candidates": 0,
                "latency_ms": latency_ms,
                "hits": [],
            }

        cand_indices = np.array([self.id_to_idx[cid] for cid in candidate_ids], dtype=np.int64)
        norm_query = normalize_text(query)
        content_query = " ".join(t for t in norm_query.split() if t not in SPANISH_STOPWORDS) or norm_query
        query_tokens = extract_distinctive_tokens(query)
        has_risk_intent = only_flagged or any(t in RISK_INTENT_TOKENS for t in norm_query.split())

        # Lexical word TF-IDF cosine
        q_word = self.word_vectorizer.transform([norm_query])
        word_scores = (self.word_matrix[cand_indices] @ q_word.T).toarray().ravel()

        # Subword char TF-IDF cosine (handles Spanish morphology & partial names)
        q_char = self.char_vectorizer.transform([content_query])
        char_scores = (self.char_matrix[cand_indices] @ q_char.T).toarray().ravel()

        # Dense TruncatedSVD semantic cosine
        if self.svd is not None and self.dense_matrix is not None:
            q_stacked = sparse.hstack([q_word, q_char], format="csr")
            q_dense = normalize(self.svd.transform(q_stacked), norm="l2").ravel()
            svd_scores = np.maximum(0.0, self.dense_matrix[cand_indices] @ q_dense)
        else:
            svd_scores = np.zeros(total_candidates, dtype=np.float64)

        scored_hits: list[dict[str, Any]] = []
        for pos, cid in enumerate(candidate_ids):
            doc_idx = int(cand_indices[pos])
            meta = self.doc_metadata[cid]
            matched_cnt, overlap_ratio = compute_content_overlap(
                query_tokens, self.doc_tokens[doc_idx]
            )

            # Blend lexical word, character n-gram, and dense SVD semantic similarities
            raw_semantic = (
                0.55 * float(word_scores[pos])
                + 0.25 * float(char_scores[pos])
                + 0.20 * float(svd_scores[pos])
            )
            # Dampen false semantic score when zero distinctive content tokens match
            if query_tokens and matched_cnt == 0:
                semantic_score = round(raw_semantic * 0.20, 4)
            else:
                semantic_score = round(min(1.0, max(0.0, raw_semantic)), 4)

            # Structured boost for explicit entity/municipality/flag alignment (only if semantically relevant)
            boost = 0.0
            if matched_cnt > 0:
                if has_risk_intent and meta["flags_count"] > 0:
                    boost += 0.05
                mun_norm = normalize_text(meta["municipio"])
                if mun_norm and mun_norm in norm_query:
                    boost += 0.08
                sup_norm = normalize_text(meta["nombre_contratista"])
                if sup_norm and len(sup_norm) >= 6 and (
                    sup_norm in norm_query
                    or fuzz.partial_ratio(sup_norm, norm_query) >= 88.0
                ):
                    boost += 0.12
                buy_norm = normalize_text(meta["nombre_entidad"])
                if "invias" in norm_query and "invias" in buy_norm:
                    boost += 0.08

            structured_boost = round(boost, 4)
            combined_score = round(min(1.0, semantic_score + structured_boost), 4)

            scored_hits.append(
                {
                    "id_contrato": cid,
                    "score": combined_score,
                    "semantic_score": semantic_score,
                    "structured_boost": structured_boost,
                    "content_overlap": round(overlap_ratio, 4),
                    "matched_tokens": matched_cnt,
                    "nombre_entidad": meta["nombre_entidad"],
                    "nombre_contratista": meta["nombre_contratista"],
                    "departamento": meta["departamento"],
                    "modalidad_contratacion": meta["modalidad_contratacion"],
                    "objeto_contrato": meta["objeto_contrato"],
                    "valor_total": meta["valor_total"],
                    "flags_count": int(meta["flags_count"]),
                    "dataset_version": meta["dataset_version"],
                    "cutoff_date": meta["cutoff_date"],
                    "lineage_hash": meta["lineage_hash"],
                }
            )

        scored_hits.sort(
            key=lambda h: (h["score"], h["semantic_score"], h["content_overlap"], h["id_contrato"]),
            reverse=True,
        )

        # Strip internal helper keys from public API hit payload? Keep clean schema-compatible dict
        top_hits = scored_hits[: max(1, int(top_k))]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "query": query,
            "total_candidates": total_candidates,
            "latency_ms": latency_ms,
            "hits": top_hits,
        }
