"""Auditable Red Flag rules engine (Ley 80/1150/1474) and calibration validator."""

from __future__ import annotations

from data_science.red_flags.rules import (
    RULE_METADATA,
    RULE_SQL_DEFINITIONS,
    RuleThresholds,
    compute_rule_sql_hash,
    evaluate_red_flags,
    run_red_flags,
)

__all__ = [
    "RULE_METADATA",
    "RULE_SQL_DEFINITIONS",
    "RuleThresholds",
    "compute_rule_sql_hash",
    "evaluate_red_flags",
    "run_red_flags",
]
