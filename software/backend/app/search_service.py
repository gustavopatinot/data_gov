"""Hybrid Search & Grounded Forensic RAG service for SECOP Intelligence.

Delegates ``/api/v1/search/hybrid`` and ``/api/v1/rag/query`` to
``data_science.hybrid_search`` (``HybridSearchEngine`` and
``answer_forensic_question``) whenever the Data Science module is available
and its index is present. Otherwise falls back cleanly to a deterministic,
100% grounded lexical+structured search & RAG engine directly over the
read-only Gold DuckDB repository, preserving identical OpenAPI schemas and
exact DECIMAL(18,2) citations.
"""

from __future__ import annotations

import importlib
import inspect
import logging
import math
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from software.backend.app.repository import GoldRepository
from software.backend.app.schemas import (
    HybridSearchHit,
    HybridSearchRequest,
    HybridSearchResponse,
    RagCitation,
    RagQueryRequest,
    RagQueryResponse,
    format_decimal,
    format_iso_date,
)

logger = logging.getLogger("secop.search_service")

SPANISH_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "al",
        "algo",
        "ante",
        "bajo",
        "con",
        "contra",
        "cual",
        "cuales",
        "cuanto",
        "cuantos",
        "de",
        "del",
        "desde",
        "donde",
        "el",
        "ella",
        "en",
        "entre",
        "es",
        "esta",
        "estan",
        "este",
        "fue",
        "fueron",
        "ha",
        "han",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "o",
        "para",
        "pero",
        "por",
        "que",
        "quien",
        "se",
        "si",
        "sin",
        "sobre",
        "son",
        "su",
        "sus",
        "tiene",
        "tienen",
        "tuvo",
        "tuvieron",
        "un",
        "una",
        "unas",
        "uno",
        "unos",
        "y",
    }
)

TOKEN_RE = re.compile(r"[a-z0-9]+")
MIN_GROUNDING_SEMANTIC_SCORE = 0.14


def _normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _tokenize(text: str) -> list[str]:
    norm = _normalize_text(text)
    return [
        tok
        for tok in TOKEN_RE.findall(norm)
        if len(tok) >= 2 and tok not in SPANISH_STOPWORDS
    ]


def _load_ds_module() -> tuple[Any | None, Any | None]:
    """Attempt to import HybridSearchEngine and answer_forensic_question from data_science."""
    engine_cls = None
    rag_fn = None
    for mod_name in (
        "data_science.hybrid_search",
        "data_science.hybrid_search.engine",
        "data_science.hybrid_search.rag",
    ):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        if engine_cls is None and hasattr(mod, "HybridSearchEngine"):
            engine_cls = mod.HybridSearchEngine
        if rag_fn is None and hasattr(mod, "answer_forensic_question"):
            rag_fn = mod.answer_forensic_question
    return engine_cls, rag_fn


def _attr_or_key(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class SearchService:
    """Facade delegating to data_science.hybrid_search with deterministic Gold fallback."""

    def __init__(self, repo: GoldRepository, data_dir: Path | str) -> None:
        self.repo = repo
        self.data_dir = Path(data_dir)
        self._cached_engine: Any | None = None
        self._cached_mtime: float | None = None

    def _index_path(self) -> Path:
        return self.data_dir / "hybrid_index.joblib"

    def _build_ds_engine(self, engine_cls: Any) -> Any | None:
        try:
            index_file = self._index_path()
            if index_file.exists() and hasattr(engine_cls, "load"):
                mtime = index_file.stat().st_mtime
                if self._cached_engine is not None and self._cached_mtime == mtime:
                    return self._cached_engine
                engine = engine_cls.load(index_file)
                self._cached_engine = engine
                self._cached_mtime = mtime
                return engine

            if self.repo.db_path.exists() and hasattr(engine_cls, "build_from_duckdb"):
                mtime = self.repo.db_path.stat().st_mtime
                if self._cached_engine is not None and self._cached_mtime == mtime:
                    return self._cached_engine
                engine = engine_cls.build_from_duckdb(self.repo.db_path)
                self._cached_engine = engine
                self._cached_mtime = mtime
                return engine

            sig = inspect.signature(engine_cls.__init__)
            kwargs: dict[str, Any] = {}
            if "db_path" in sig.parameters:
                kwargs["db_path"] = self.repo.db_path
            if "data_dir" in sig.parameters:
                kwargs["data_dir"] = self.data_dir
            return engine_cls(**kwargs)
        except Exception as exc:
            logger.debug("Falling back from data_science.HybridSearchEngine init: %s", exc)
            return None

    def hybrid_search(self, req: HybridSearchRequest) -> HybridSearchResponse:
        ds_result = self._try_ds_hybrid_search(req)
        if ds_result is not None:
            return ds_result
        return self._fallback_hybrid_search(req)

    def rag_query(self, req: RagQueryRequest) -> RagQueryResponse:
        ds_result = self._try_ds_rag(req)
        if ds_result is not None:
            return ds_result
        return self._fallback_rag_query(req)

    def _try_ds_hybrid_search(self, req: HybridSearchRequest) -> HybridSearchResponse | None:
        engine_cls, _ = _load_ds_module()
        if engine_cls is None:
            return None
        engine = self._build_ds_engine(engine_cls)
        if engine is None or not hasattr(engine, "search"):
            return None
        try:
            sig = inspect.signature(engine.search)
            call_kwargs: dict[str, Any] = {"query": req.query}
            optional_map = {
                "db_path": self.repo.db_path,
                "departamento": req.departamento,
                "codigo_divipola": req.codigo_divipola,
                "codigo_unspsc": req.codigo_unspsc,
                "modalidad": req.modalidad,
                "min_valor": req.min_valor,
                "max_valor": req.max_valor,
                "only_flagged": req.only_flagged,
                "top_k": req.top_k,
            }
            for param_name, val in optional_map.items():
                if param_name in sig.parameters:
                    call_kwargs[param_name] = val
            raw = engine.search(**call_kwargs)
            raw_hits = _attr_or_key(raw, "hits", raw if isinstance(raw, list) else [])
            hits = [
                HybridSearchHit(
                    id_contrato=str(_attr_or_key(h, "id_contrato", "")),
                    score=float(_attr_or_key(h, "score", 0.0)),
                    semantic_score=float(_attr_or_key(h, "semantic_score", 0.0)),
                    structured_boost=float(_attr_or_key(h, "structured_boost", 0.0)),
                    nombre_entidad=str(_attr_or_key(h, "nombre_entidad", "")),
                    nombre_contratista=str(_attr_or_key(h, "nombre_contratista", "")),
                    departamento=str(_attr_or_key(h, "departamento", "")),
                    modalidad_contratacion=str(_attr_or_key(h, "modalidad_contratacion", "")),
                    objeto_contrato=str(_attr_or_key(h, "objeto_contrato", "")),
                    valor_total=format_decimal(_attr_or_key(h, "valor_total", "0.00")),
                    flags_count=int(_attr_or_key(h, "flags_count", 0)),
                    dataset_version=str(_attr_or_key(h, "dataset_version", "")),
                    cutoff_date=format_iso_date(_attr_or_key(h, "cutoff_date", "")),
                    lineage_hash=str(_attr_or_key(h, "lineage_hash", "")),
                )
                for h in raw_hits
            ]
            return HybridSearchResponse(
                query=str(_attr_or_key(raw, "query", req.query)),
                total_candidates=int(_attr_or_key(raw, "total_candidates", len(hits))),
                latency_ms=round(float(_attr_or_key(raw, "latency_ms", 0.0)), 2),
                hits=hits,
            )
        except Exception as exc:
            logger.warning("DS hybrid search failed, using Gold DuckDB fallback: %s", exc)
            return None

    def _try_ds_rag(self, req: RagQueryRequest) -> RagQueryResponse | None:
        engine_cls, rag_fn = _load_ds_module()
        if rag_fn is None:
            return None
        try:
            sig = inspect.signature(rag_fn)
            call_kwargs: dict[str, Any] = {}
            if "question" in sig.parameters:
                call_kwargs["question"] = req.question
            elif "query" in sig.parameters:
                call_kwargs["query"] = req.question
            if "db_path" in sig.parameters:
                call_kwargs["db_path"] = self.repo.db_path
            if "data_dir" in sig.parameters:
                call_kwargs["data_dir"] = self.data_dir
            if "index_path" in sig.parameters and self._index_path().exists():
                call_kwargs["index_path"] = self._index_path()
            if "engine" in sig.parameters and engine_cls is not None:
                engine = self._build_ds_engine(engine_cls)
                if engine is None:
                    return None
                call_kwargs["engine"] = engine
            for param_name, val in (
                ("departamento", req.departamento),
                ("codigo_unspsc", req.codigo_unspsc),
                ("only_flagged", req.only_flagged),
                ("top_k", req.top_k),
            ):
                if param_name in sig.parameters:
                    call_kwargs[param_name] = val
            raw = rag_fn(**call_kwargs)
            raw_citations = _attr_or_key(raw, "citations", [])
            citations = [
                RagCitation(
                    id_contrato=str(_attr_or_key(c, "id_contrato", "")),
                    nombre_entidad=str(_attr_or_key(c, "nombre_entidad", "")),
                    nombre_contratista=str(_attr_or_key(c, "nombre_contratista", "")),
                    valor_total=format_decimal(_attr_or_key(c, "valor_total", "0.00")),
                    valor_adiciones=format_decimal(_attr_or_key(c, "valor_adiciones", "0.00")),
                    dataset_version=str(_attr_or_key(c, "dataset_version", "")),
                    cutoff_date=format_iso_date(_attr_or_key(c, "cutoff_date", "")),
                    lineage_hash=str(_attr_or_key(c, "lineage_hash", "")),
                    red_flag_rules=[str(r) for r in _attr_or_key(c, "red_flag_rules", [])],
                )
                for c in raw_citations
            ]
            ds_ver, cutoff = self.repo.get_lineage_metadata()
            return RagQueryResponse(
                question=str(_attr_or_key(raw, "question", req.question)),
                grounded=bool(_attr_or_key(raw, "grounded", False)),
                refusal_reason=_attr_or_key(raw, "refusal_reason", None),
                answer=str(_attr_or_key(raw, "answer", "")),
                citations=citations,
                latency_ms=round(float(_attr_or_key(raw, "latency_ms", 0.0)), 2),
                dataset_version=str(_attr_or_key(raw, "dataset_version", ds_ver)),
                cutoff_date=format_iso_date(_attr_or_key(raw, "cutoff_date", cutoff)),
            )
        except Exception as exc:
            logger.warning("DS forensic RAG failed, using Gold DuckDB fallback: %s", exc)
            return None

    def _score_candidates(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        departamento: str | None = None,
        only_flagged: bool = False,
    ) -> list[tuple[dict[str, Any], float, float, float]]:
        query_tokens = _tokenize(query)
        if not query_tokens or not candidates:
            return []

        doc_token_lists: list[list[str]] = []
        df: Counter[str] = Counter()

        for cand in candidates:
            searchable = " ".join(
                [
                    cand["id_contrato"],
                    cand["objeto_contrato"],
                    cand["nombre_entidad"],
                    cand["nombre_contratista"],
                    cand["departamento"],
                    cand["municipio"],
                    cand["modalidad_contratacion"],
                    cand["descripcion_unspsc"],
                    cand["flag_text"],
                    " ".join(cand["red_flag_rules"]),
                    "sancion paco" if cand["tiene_sancion_paco"] else "",
                ]
            )
            tokens = _tokenize(searchable)
            doc_token_lists.append(tokens)
            for unique_tok in set(tokens):
                df[unique_tok] += 1

        n_docs = len(candidates)
        query_counts = Counter(query_tokens)
        q_weights: dict[str, float] = {}
        for tok, freq in query_counts.items():
            idf = math.log((n_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0
            q_weights[tok] = (1.0 + math.log(freq)) * idf
        q_norm = math.sqrt(sum(w * w for w in q_weights.values())) or 1.0

        norm_query = _normalize_text(query)
        scored: list[tuple[dict[str, Any], float, float, float]] = []

        for cand, d_tokens in zip(candidates, doc_token_lists, strict=True):
            d_counts = Counter(d_tokens)
            dot = 0.0
            d_sq = 0.0
            matched_terms = 0
            for tok, freq in d_counts.items():
                idf = math.log((n_docs + 1.0) / (df[tok] + 1.0)) + 1.0
                w = (1.0 + math.log(freq)) * idf
                d_sq += w * w
                if tok in q_weights:
                    dot += w * q_weights[tok]
                    matched_terms += 1

            if matched_terms == 0:
                continue

            cosine = dot / (q_norm * (math.sqrt(d_sq) or 1.0))
            coverage = matched_terms / len(q_weights)
            semantic_score = min(1.0, round(0.55 * cosine + 0.45 * coverage, 4))

            structured_boost = 0.0
            if cand["id_contrato"].lower() in norm_query:
                structured_boost += 0.30
            if departamento and cand["departamento"].lower() == departamento.lower():
                structured_boost += 0.08
            if cand["flags_count"] > 0:
                structured_boost += 0.10 if only_flagged else 0.04
            if cand["tiene_sancion_paco"] and "paco" in norm_query:
                structured_boost += 0.12
            if _normalize_text(cand["nombre_contratista"]) in norm_query:
                structured_boost += 0.15
            structured_boost = round(min(0.40, structured_boost), 4)

            combined = round(min(1.0, semantic_score + structured_boost), 4)
            scored.append((cand, combined, semantic_score, structured_boost))

        scored.sort(
            key=lambda item: (item[1], item[2], item[0]["flags_count"], item[0]["id_contrato"]),
            reverse=True,
        )
        return scored

    def _fallback_hybrid_search(self, req: HybridSearchRequest) -> HybridSearchResponse:
        t0 = time.perf_counter()
        candidates = self.repo.fetch_search_candidates(
            departamento=req.departamento,
            codigo_divipola=req.codigo_divipola,
            codigo_unspsc=req.codigo_unspsc,
            modalidad=req.modalidad,
            min_valor=req.min_valor,
            max_valor=req.max_valor,
            only_flagged=req.only_flagged,
        )
        scored = self._score_candidates(
            req.query,
            candidates,
            departamento=req.departamento,
            only_flagged=req.only_flagged,
        )
        hits = [
            HybridSearchHit(
                id_contrato=cand["id_contrato"],
                score=combined,
                semantic_score=sem,
                structured_boost=boost,
                nombre_entidad=cand["nombre_entidad"],
                nombre_contratista=cand["nombre_contratista"],
                departamento=cand["departamento"],
                modalidad_contratacion=cand["modalidad_contratacion"],
                objeto_contrato=cand["objeto_contrato"],
                valor_total=cand["valor_total"],
                flags_count=cand["flags_count"],
                dataset_version=cand["dataset_version"],
                cutoff_date=cand["cutoff_date"],
                lineage_hash=cand["lineage_hash"],
            )
            for cand, combined, sem, boost in scored[: req.top_k]
        ]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return HybridSearchResponse(
            query=req.query,
            total_candidates=len(candidates),
            latency_ms=latency_ms,
            hits=hits,
        )

    def _fallback_rag_query(self, req: RagQueryRequest) -> RagQueryResponse:
        t0 = time.perf_counter()
        dataset_version, cutoff_date = self.repo.get_lineage_metadata()
        candidates = self.repo.fetch_search_candidates(
            departamento=req.departamento,
            codigo_unspsc=req.codigo_unspsc,
            only_flagged=req.only_flagged,
        )
        scored = self._score_candidates(
            req.question,
            candidates,
            departamento=req.departamento,
            only_flagged=req.only_flagged,
        )
        strong_matches = [item for item in scored if item[2] >= MIN_GROUNDING_SEMANTIC_SCORE][
            : req.top_k
        ]

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if not strong_matches:
            refusal = (
                "Evidencia insuficiente en la capa Gold de SECOP para responder con citas "
                "verificables bajo los filtros suministrados."
            )
            return RagQueryResponse(
                question=req.question,
                grounded=False,
                refusal_reason=refusal,
                answer=(
                    f"Rechazo seguro (sin evidencia verificable): no se encontraron contratos en "
                    f"el corte {dataset_version} ({cutoff_date}) que respalden la pregunta "
                    f"sin especulación."
                ),
                citations=[],
                latency_ms=latency_ms,
                dataset_version=dataset_version,
                cutoff_date=cutoff_date,
            )

        citations: list[RagCitation] = []
        evidence_lines: list[str] = []
        for cand, _combined, _sem, _boost in strong_matches:
            citations.append(
                RagCitation(
                    id_contrato=cand["id_contrato"],
                    nombre_entidad=cand["nombre_entidad"],
                    nombre_contratista=cand["nombre_contratista"],
                    valor_total=cand["valor_total"],
                    valor_adiciones=cand["valor_adiciones"],
                    dataset_version=cand["dataset_version"],
                    cutoff_date=cand["cutoff_date"],
                    lineage_hash=cand["lineage_hash"],
                    red_flag_rules=cand["red_flag_rules"],
                )
            )
            rules_label = (
                f" | Alertas: {', '.join(cand['red_flag_rules'])}"
                if cand["red_flag_rules"]
                else " | Sin alertas Red Flag"
            )
            evidence_lines.append(
                f"- Contrato {cand['id_contrato']} ({cand['nombre_entidad']} → "
                f"{cand['nombre_contratista']}, {cand['municipio']}, {cand['departamento']}): "
                f"valor_total COP {cand['valor_total']} (adiciones COP {cand['valor_adiciones']}). "
                f"Objeto: {cand['objeto_contrato']}{rules_label}."
            )

        answer = (
            f"Hallazgos verificados en la capa Gold de SECOP "
            f"(corte {dataset_version}, fecha {cutoff_date}):\n"
            + "\n".join(evidence_lines)
        )
        return RagQueryResponse(
            question=req.question,
            grounded=True,
            refusal_reason=None,
            answer=answer,
            citations=citations,
            latency_ms=latency_ms,
            dataset_version=dataset_version,
            cutoff_date=cutoff_date,
        )
