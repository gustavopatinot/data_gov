"""Tests for Modo Colombia v2 Gold analytics tables and expanded TED Contract Graph."""

from __future__ import annotations

import json
import shutil
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from data_science.common import CENT
from data_science.data_quality.ppds_quality import run_ppds_data_quality
from data_science.markets.analytics import classify_hhi_tier

V2_GOLD_TABLES: tuple[str, ...] = (
    "gold_market_concentration",
    "gold_procurement_scores",
    "gold_data_quality_metrics",
)


def test_v2_gold_tables_match_contract_schema_and_parquet_types(
    ds_batch_env: dict[str, Path],
) -> None:
    contract = json.loads(
        (ds_batch_env["contracts_dir"] / "gold_analytics.schema.json").read_text(encoding="utf-8")
    )
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        for table_name in V2_GOLD_TABLES:
            expected_cols = contract["tables"][table_name]["columns"]
            actual_rows = con.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'main' AND table_name = ?
                ORDER BY ordinal_position
                """,
                [table_name],
            ).fetchall()
            actual_cols = {name: dtype for name, dtype in actual_rows}
            assert list(actual_cols.keys()) == list(expected_cols.keys()), (
                f"Column mismatch in {table_name}: {actual_cols} vs {expected_cols}"
            )
            for col_name, exp_type in expected_cols.items():
                assert actual_cols[col_name] == exp_type, (
                    f"Type mismatch in {table_name}.{col_name}: {actual_cols[col_name]} != {exp_type}"
                )
    finally:
        con.close()

    # Verify strict PyArrow Parquet DECIMAL exports for all 3 v2 tables
    gold_dir = ds_batch_env["gold_dir"]
    expected_decimal_types = {
        "valor_total_cop": pa.decimal128(18, 2),
        "hhi_index": pa.decimal128(10, 2),
        "top4_share_pct": pa.decimal128(6, 2),
        "single_bidder_pct": pa.decimal128(6, 2),
        "direct_contracting_pct": pa.decimal128(6, 2),
        "consortium_share_pct": pa.decimal128(6, 2),
        "avg_good_procurement_score": pa.decimal128(6, 2),
        "transparency_score": pa.decimal128(6, 2),
        "integrity_score": pa.decimal128(6, 2),
        "good_procurement_score": pa.decimal128(6, 2),
        "pct_complete_fields": pa.decimal128(6, 2),
        "pct_valid_dian_dv": pa.decimal128(6, 2),
        "pct_open_competition": pa.decimal128(6, 2),
        "pct_multi_bidder": pa.decimal128(6, 2),
        "rf001_rate_pct": pa.decimal128(6, 2),
        "rf002_rate_pct": pa.decimal128(6, 2),
        "rf003_rate_pct": pa.decimal128(6, 2),
        "rf004_rate_pct": pa.decimal128(6, 2),
        "rf005_rate_pct": pa.decimal128(6, 2),
        "completeness_pct": pa.decimal128(6, 2),
        "valid_dian_dv_pct": pa.decimal128(6, 2),
        "leading_zeros_preserved_pct": pa.decimal128(6, 2),
        "exact_decimal_pct": pa.decimal128(6, 2),
        "overall_quality_score": pa.decimal128(6, 2),
    }
    for tbl in V2_GOLD_TABLES:
        pq_path = gold_dir / f"{tbl}.parquet"
        assert pq_path.exists(), f"Missing Parquet export: {pq_path}"
        arrow_tbl = pq.read_table(pq_path)
        assert arrow_tbl.num_rows > 0
        for field in arrow_tbl.schema:
            if field.name in expected_decimal_types:
                assert field.type == expected_decimal_types[field.name], (
                    f"{tbl}.{field.name}: expected {expected_decimal_types[field.name]}, got {field.type}"
                )


def test_market_concentration_hhi_cr4_and_leading_zeros(
    ds_batch_env: dict[str, Path],
) -> None:
    assert classify_hhi_tier(Decimal("2500.00")) == "HIGHLY_CONCENTRATED"
    assert classify_hhi_tier(Decimal("2499.99")) == "MODERATELY_CONCENTRATED"
    assert classify_hhi_tier(Decimal("1500.00")) == "MODERATELY_CONCENTRATED"
    assert classify_hhi_tier(Decimal("1499.99")) == "COMPETITIVE"

    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        total_gold_val = con.execute("SELECT SUM(valor_total) FROM main.gold_contracts").fetchone()[0]
        distinct_unspsc = con.execute(
            "SELECT COUNT(DISTINCT codigo_unspsc) FROM main.gold_contracts"
        ).fetchone()[0]
        resolved_ids = {
            r[0]
            for r in con.execute("SELECT entity_id FROM main.gold_resolved_entities").fetchall()
        }

        rows = con.execute(
            """
            SELECT
                codigo_unspsc,
                total_contratos,
                unique_buyers,
                unique_suppliers,
                valor_total_cop,
                hhi_index,
                hhi_tier,
                top4_share_pct,
                single_bidder_pct,
                direct_contracting_pct,
                consortium_share_pct,
                avg_good_procurement_score,
                top_supplier_entity_id,
                top_supplier_name
            FROM main.gold_market_concentration
            ORDER BY codigo_unspsc
            """
        ).fetchall()

        assert len(rows) == distinct_unspsc
        codes = {r[0] for r in rows}
        assert "01010100" in codes  # Leading zero UNSPSC preserved

        sum_sector_val = Decimal("0.00")
        for row in rows:
            (
                unspsc,
                total_c,
                u_buyers,
                u_suppliers,
                val_cop,
                hhi,
                tier,
                cr4,
                single_b,
                direct_pct,
                cons_pct,
                avg_gps,
                top_sup_id,
                top_sup_name,
            ) = row
            assert len(unspsc) == 8 and unspsc.isdigit()
            assert total_c > 0 and u_buyers > 0 and u_suppliers > 0
            assert isinstance(val_cop, Decimal) and val_cop > Decimal("0.00")
            sum_sector_val += val_cop

            assert isinstance(hhi, Decimal)
            assert Decimal("0.00") <= hhi <= Decimal("10000.00")
            assert tier == classify_hhi_tier(hhi)

            for pct_val in (cr4, single_b, direct_pct, cons_pct, avg_gps):
                assert isinstance(pct_val, Decimal)
                assert Decimal("0.00") <= pct_val <= Decimal("100.00")

            assert top_sup_id.startswith("ENT-")
            assert top_sup_id in resolved_ids
            assert len(top_sup_name) > 0

        assert sum_sector_val == total_gold_val
    finally:
        con.close()


def test_good_procurement_scores_exact_formulas_and_bounds(
    ds_batch_env: dict[str, Path],
) -> None:
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        total_gold_val = con.execute("SELECT SUM(valor_total) FROM main.gold_contracts").fetchone()[0]
        distinct_buyers = con.execute(
            "SELECT COUNT(DISTINCT nit_entidad_norm) FROM main.gold_contracts"
        ).fetchone()[0]

        rows = con.execute(
            """
            SELECT
                nit_entidad_norm,
                codigo_divipola,
                total_contratos,
                valor_total_cop,
                transparency_score,
                integrity_score,
                good_procurement_score,
                pct_complete_fields,
                pct_valid_dian_dv,
                pct_open_competition,
                pct_multi_bidder,
                rf001_rate_pct,
                rf002_rate_pct,
                rf003_rate_pct,
                rf004_rate_pct,
                rf005_rate_pct
            FROM main.gold_procurement_scores
            ORDER BY nit_entidad_norm
            """
        ).fetchall()

        assert len(rows) == distinct_buyers
        divipolas = {r[1] for r in rows}
        assert "05001" in divipolas  # Leading zero DIVIPOLA preserved

        sum_buyer_val = Decimal("0.00")
        for row in rows:
            (
                nit_ent,
                divipola,
                total_c,
                val_cop,
                t_score,
                i_score,
                g_score,
                pct_comp,
                pct_dv,
                pct_open,
                pct_multi,
                rf1,
                rf2,
                rf3,
                rf4,
                rf5,
            ) = row
            assert nit_ent.isdigit()
            assert len(divipola) == 5 and divipola.isdigit()
            assert total_c > 0
            assert isinstance(val_cop, Decimal) and val_cop > Decimal("0.00")
            sum_buyer_val += val_cop

            for score_val in (
                t_score,
                i_score,
                g_score,
                pct_comp,
                pct_dv,
                pct_open,
                pct_multi,
                rf1,
                rf2,
                rf3,
                rf4,
                rf5,
            ):
                assert isinstance(score_val, Decimal)
                assert Decimal("0.00") <= score_val <= Decimal("100.00")

            expected_t = (
                Decimal("0.40") * pct_comp
                + Decimal("0.20") * pct_dv
                + Decimal("0.25") * pct_open
                + Decimal("0.15") * pct_multi
            ).quantize(CENT, rounding=ROUND_HALF_UP)
            assert t_score == expected_t

            penalty = (
                Decimal("1.0") * rf1
                + Decimal("1.5") * rf2
                + Decimal("1.0") * rf3
                + Decimal("2.0") * rf4
                + Decimal("1.0") * rf5
            )
            expected_i = min(Decimal("100.00"), max(Decimal("0.00"), Decimal("100.00") - penalty)).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            assert i_score == expected_i

            expected_g = ((t_score + i_score) / Decimal("2")).quantize(CENT, rounding=ROUND_HALF_UP)
            assert g_score == expected_g

        assert sum_buyer_val == total_gold_val
    finally:
        con.close()


def test_ppds_data_quality_scopes_and_sentinel_detection(
    ds_batch_env: dict[str, Path],
    tmp_path: Path,
) -> None:
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        rows = con.execute(
            """
            SELECT
                metric_id,
                scope_type,
                scope_key,
                scope_label,
                total_records,
                completeness_pct,
                valid_dian_dv_pct,
                leading_zeros_preserved_pct,
                exact_decimal_pct,
                sentinel_or_null_count,
                quarantine_count,
                overall_quality_score
            FROM main.gold_data_quality_metrics
            """
        ).fetchall()

        by_scope: dict[str, list[tuple]] = {"GLOBAL": [], "SOURCE": [], "BUYER": []}
        for r in rows:
            assert r[1] in by_scope
            by_scope[r[1]].append(r)
            for pct_col in (r[5], r[6], r[7], r[8], r[11]):
                assert isinstance(pct_col, Decimal)
                assert Decimal("0.00") <= pct_col <= Decimal("100.00")

        # 1 GLOBAL row
        assert len(by_scope["GLOBAL"]) == 1
        g = by_scope["GLOBAL"][0]
        assert g[0] == "GLOBAL:ALL"
        assert g[2] == "ALL"
        assert g[3] == "Consolidado Nacional SECOP"
        assert g[4] == 220
        assert g[7] == Decimal("100.00")  # DIVIPOLA len=5 & UNSPSC len=8
        assert g[8] == Decimal("100.00")  # Exact DECIMAL(18,2)
        assert g[10] == 0

        # SOURCE rows (secop_i, secop_ii, tvec) sum to GLOBAL
        source_keys = {r[2] for r in by_scope["SOURCE"]}
        assert source_keys == {"secop_i", "secop_ii", "tvec"}
        assert sum(r[4] for r in by_scope["SOURCE"]) == g[4]

        # BUYER rows sum to GLOBAL
        distinct_buyers = con.execute(
            "SELECT COUNT(DISTINCT nit_entidad_norm) FROM main.gold_contracts"
        ).fetchone()[0]
        assert len(by_scope["BUYER"]) == distinct_buyers
        assert sum(r[4] for r in by_scope["BUYER"]) == g[4]
    finally:
        con.close()

    # Mutate an isolated copy of the DB to verify sentinel & quarantine detection
    mutated_db = tmp_path / "mutated_quality.duckdb"
    shutil.copy2(ds_batch_env["db_path"], mutated_db)
    con_m = duckdb.connect(str(mutated_db))
    try:
        con_m.execute(
            """
            UPDATE main.gold_contracts
            SET objeto_contrato = 'No Definido',
                codigo_divipola = '5001',
                nit_entidad_raw = '900412881-0'
            WHERE id_contrato = (SELECT MIN(id_contrato) FROM main.gold_contracts)
            """
        )
        run_ppds_data_quality(con_m)
        g_mut = con_m.execute(
            """
            SELECT sentinel_or_null_count, quarantine_count, leading_zeros_preserved_pct,
                   completeness_pct, overall_quality_score
            FROM main.gold_data_quality_metrics
            WHERE metric_id = 'GLOBAL:ALL'
            """
        ).fetchone()
        assert g_mut is not None
        assert g_mut[0] >= 1  # Sentinel 'No Definido' detected
        assert g_mut[1] >= 1  # Truncated DIVIPOLA '5001' flagged for quarantine
        assert g_mut[2] < Decimal("100.00")
        assert g_mut[3] < Decimal("100.00")
        assert g_mut[4] < Decimal("100.00")
    finally:
        con_m.close()


def test_expanded_contract_graph_has_all_five_ted_relation_types(
    ds_batch_env: dict[str, Path],
) -> None:
    con = duckdb.connect(str(ds_batch_env["db_path"]), read_only=True)
    try:
        rel_counts = dict(
            con.execute(
                "SELECT relation_type, COUNT(*) FROM main.gold_entity_graph_edges GROUP BY 1"
            ).fetchall()
        )
        expected_relations = {
            "CONTRACTED_WITH",
            "MEMBER_OF",
            "EXECUTED_IN",
            "IN_SECTOR",
            "HAS_SANCTION",
        }
        assert set(rel_counts.keys()) == expected_relations
        for rel in expected_relations:
            assert rel_counts[rel] > 0, f"Expected >0 edges for {rel}"

        # EXECUTED_IN: BUY-<nit> (BUYER) -> MUN-<divipola> (MUNICIPALITY)
        exec_edges = con.execute(
            """
            SELECT source_id, source_type, target_id, target_label, target_type, total_valor_cop
            FROM main.gold_entity_graph_edges
            WHERE relation_type = 'EXECUTED_IN'
            """
        ).fetchall()
        assert any(e[2] == "MUN-05001" for e in exec_edges)
        for src_id, src_t, tgt_id, tgt_lbl, tgt_t, val_cop in exec_edges:
            assert src_id.startswith("BUY-")
            assert src_t == "BUYER"
            assert tgt_id.startswith("MUN-") and len(tgt_id) == 9  # MUN- + 5 digits
            assert "(" in tgt_lbl and tgt_lbl.endswith(")")
            assert tgt_t == "MUNICIPALITY"
            assert isinstance(val_cop, Decimal) and val_cop > Decimal("0.00")

        # IN_SECTOR: ENT-<nit> (SUPPLIER|CONSORTIUM_UT) -> UNSPSC-<code> (UNSPSC_SECTOR)
        sec_edges = con.execute(
            """
            SELECT source_id, source_type, target_id, target_label, target_type, total_valor_cop
            FROM main.gold_entity_graph_edges
            WHERE relation_type = 'IN_SECTOR'
            """
        ).fetchall()
        assert any(e[2] == "UNSPSC-01010100" for e in sec_edges)
        for src_id, src_t, tgt_id, tgt_lbl, tgt_t, val_cop in sec_edges:
            assert src_id.startswith("ENT-")
            assert src_t in {"SUPPLIER", "CONSORTIUM_UT"}
            assert tgt_id.startswith("UNSPSC-") and len(tgt_id) == 15  # UNSPSC- + 8 digits
            assert "(" in tgt_lbl and tgt_lbl.endswith(")")
            assert tgt_t == "UNSPSC_SECTOR"
            assert isinstance(val_cop, Decimal) and val_cop > Decimal("0.00")

        # HAS_SANCTION: ENT-<nit> -> PACO-<nit> (PACO_SANCTION), including UT propagated sanction
        sanc_edges = con.execute(
            """
            SELECT source_id, source_type, target_id, target_label, target_type
            FROM main.gold_entity_graph_edges
            WHERE relation_type = 'HAS_SANCTION'
            """
        ).fetchall()
        sanctioned_sources = {e[0] for e in sanc_edges}
        assert {"ENT-901412996", "ENT-901523107", "ENT-901700222"}.issubset(sanctioned_sources)
        for src_id, src_t, tgt_id, tgt_lbl, tgt_t in sanc_edges:
            assert src_id.startswith("ENT-")
            assert src_t in {"SUPPLIER", "CONSORTIUM_UT"}
            assert tgt_id == f"PACO-{src_id.removeprefix('ENT-')}"
            assert tgt_lbl == "Sanción Vigente PACO/SIRI"
            assert tgt_t == "PACO_SANCTION"
    finally:
        con.close()
