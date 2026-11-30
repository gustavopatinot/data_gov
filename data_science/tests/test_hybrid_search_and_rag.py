"""Tests for Hybrid Search, Grounded Forensic RAG, verify-rag-grounding CLI, and Parquet exports."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from data_science.evals.verify_rag import main as verify_rag_main
from data_science.evals.verify_rag import verify_rag_grounding
from data_science.hybrid_search.index import HybridSearchEngine
from data_science.hybrid_search.rag import answer_forensic_question
from data_science.run_batch import DS_GOLD_TABLES


def test_hybrid_search_sql_filters_and_persistence(
    ds_batch_env: dict[str, Path],
    tmp_path: Path,
) -> None:
    engine = HybridSearchEngine.load(ds_batch_env["index_path"])
    assert len(engine.contract_ids) == 220

    # Round-trip save/load
    copy_path = tmp_path / "copy_index.joblib"
    engine.save(copy_path)
    reloaded = HybridSearchEngine.load(copy_path)
    assert len(reloaded.contract_ids) == 220

    # Leading-zero DIVIPOLA filter (05001 = Medellín) + exact Decimal min_valor
    res = reloaded.search(
        "malla vial sobrecosto adiciones",
        db_path=ds_batch_env["db_path"],
        codigo_divipola="05001",
        min_valor=Decimal("500000000.00"),
        only_flagged=True,
        top_k=5,
    )
    assert res["total_candidates"] >= 1
    assert len(res["hits"]) >= 1
    top_hit = res["hits"][0]
    assert top_hit["id_contrato"] == "CO1.PCCNTR.2026.00198"
    assert top_hit["valor_total"] == "858000000.00"
    assert top_hit["flags_count"] >= 1

    # Leading-zero UNSPSC filter (01010100 = Agropecuario)
    agro = reloaded.search(
        "insumos agropecuarios Cartagena",
        db_path=ds_batch_env["db_path"],
        codigo_unspsc="01010100",
        departamento="Bolívar",
        only_flagged=True,
        top_k=5,
    )
    assert agro["total_candidates"] == 3
    assert all(h["departamento"] == "Bolívar" for h in agro["hits"])

    # Empty result when department does not exist in dataset
    empty = reloaded.search(
        "submarinos nucleares",
        db_path=ds_batch_env["db_path"],
        departamento="Amazonas",
        top_k=5,
    )
    assert empty["total_candidates"] == 0
    assert empty["hits"] == []


def test_rag_safe_refusal_and_verified_grounding(ds_batch_env: dict[str, Path]) -> None:
    engine = HybridSearchEngine.load(ds_batch_env["index_path"])

    # Answerable question: must return grounded=True with verified contract & exact decimal
    ok = answer_forensic_question(
        "¿Cuál es el contrato de supercómputo y centro de datos atípico en Medellín?",
        db_path=ds_batch_env["db_path"],
        engine=engine,
        departamento="Antioquia",
    )
    assert ok["grounded"] is True
    assert ok["refusal_reason"] is None
    assert len(ok["citations"]) >= 1
    assert ok["citations"][0]["id_contrato"] == "CO1.PCCNTR.2026.00216"
    assert ok["citations"][0]["valor_total"] == "1850000000.00"
    assert "RF-005" in ok["citations"][0]["red_flag_rules"]

    # Out-of-scope refusal without filter (Marte)
    refusal_marte = answer_forensic_question(
        "¿Qué contratos de cohetes espaciales orbitales firmó la Gobernación de Marte en 1995?",
        db_path=ds_batch_env["db_path"],
        engine=engine,
    )
    assert refusal_marte["grounded"] is False
    assert refusal_marte["citations"] == []
    assert refusal_marte["refusal_reason"] is not None

    # Out-of-scope refusal with filter (Amazonas)
    refusal_amazonas = answer_forensic_question(
        "¿Cuánto gastó la Alcaldía de Leticia en submarinos nucleares en el departamento de Amazonas?",
        db_path=ds_batch_env["db_path"],
        engine=engine,
        departamento="Amazonas",
    )
    assert refusal_amazonas["grounded"] is False
    assert refusal_amazonas["citations"] == []
    assert refusal_amazonas["refusal_reason"] is not None


def test_verify_rag_grounding_cli_100_percent_pass(ds_batch_env: dict[str, Path]) -> None:
    questions_path = ds_batch_env["fixtures_dir"] / "rag_eval_questions.json"
    report = verify_rag_grounding(
        db_path=ds_batch_env["db_path"],
        questions_path=questions_path,
        index_path=ds_batch_env["index_path"],
    )
    assert report["passed"] is True, f"RAG verification failed: {report}"
    assert report["citation_verification_rate"] == 1.0
    assert report["exact_decimal_amount_rate"] == 1.0
    assert report["answerable_accuracy"] == 1.0
    assert report["safe_refusal_rate"] == 1.0
    assert report["p95_latency_ms"] < 500.0

    exit_code = verify_rag_main(
        [
            "--db-path",
            str(ds_batch_env["db_path"]),
            "--questions",
            str(questions_path),
            "--index-path",
            str(ds_batch_env["index_path"]),
        ]
    )
    assert exit_code == 0


def test_gold_parquet_exports_preserve_exact_decimal128_types(
    ds_batch_env: dict[str, Path],
) -> None:
    gold_dir = ds_batch_env["gold_dir"]
    monetary_cols = {
        "valor_total_cop",
        "valor_participacion_cop",
        "total_valor_cop",
        "metric_value",
        "threshold_value",
        "valor_en_riesgo_cop",
    }
    for tbl in DS_GOLD_TABLES:
        pq_path = gold_dir / f"{tbl}.parquet"
        assert pq_path.exists(), f"Missing Gold Parquet export: {pq_path}"
        table = pq.read_table(pq_path)
        assert table.num_rows > 0
        for field in table.schema:
            if field.name in monetary_cols:
                assert field.type == pa.decimal128(18, 2), (
                    f"{tbl}.{field.name} must be decimal128(18, 2), got {field.type}"
                )
