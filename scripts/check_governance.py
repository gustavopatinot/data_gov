#!/usr/bin/env python3
"""Governance guardrail enforcing SECOP Intelligence workspace rules.

Checks:
1. No float annotations on monetary fields in Python source files.
2. No raw data files (.parquet, .csv, .duckdb, .db) tracked outside allowed patterns,
   and no repository file > 5 MB.
3. No Jupyter notebooks (.ipynb) in production directories.
4. Contracts and governance files exist and are valid JSON/YAML.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB hard limit
FORBIDDEN_EXTENSIONS = {".parquet", ".csv", ".tsv", ".duckdb", ".db", ".sqlite", ".arrow"}
PRODUCTION_DIRS = ("data_engineering", "data_science", "software")
IGNORED_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "data",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "target",
    "dbt_packages",
    "dist",
}

MONETARY_FLOAT_PATTERN = re.compile(
    r"\b(?:valor|monto|presupuesto|adicion|cuantia|precio|importe)[a-z0-9_]*\s*:\s*(?:Optional\[)?float\b",
    re.IGNORECASE,
)


def iter_repo_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        if path.is_file():
            files.append(path)
    return files


def check_governance(root: Path = REPO_ROOT) -> list[str]:
    violations: list[str] = []

    required_paths = [
        root / ".antigravity/rules/secop-governance.md",
        root / "contracts/secop_bronze.schema.json",
        root / "contracts/secop_silver_ocds.json",
        root / "contracts/gold_analytics.schema.json",
        root / "contracts/api_v1.openapi.yaml",
    ]
    for req in required_paths:
        if not req.exists():
            violations.append(f"[CONTRACTS] Missing required governance/contract file: {req.relative_to(root)}")

    for path in iter_repo_files(root):
        rel = path.relative_to(root)
        size = path.stat().st_size

        # Rule 3: No file > 5 MB in repo
        if size > MAX_FILE_BYTES:
            violations.append(f"[RULE-3] File exceeds 5 MB limit ({size:,} bytes): {rel}")

        # Rule 3: No raw data files in repo
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            violations.append(f"[RULE-3] Forbidden raw data file in repository: {rel}")

        # Rule 4: No notebooks in production directories
        if path.suffix.lower() == ".ipynb" and rel.parts and rel.parts[0] in PRODUCTION_DIRS:
            violations.append(f"[RULE-4] Notebook prohibited in production directory: {rel}")

        # Rule 1: No float types on monetary fields in Python code
        if path.suffix == ".py" and rel.parts and rel.parts[0] in PRODUCTION_DIRS:
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if MONETARY_FLOAT_PATTERN.search(line):
                    violations.append(
                        f"[RULE-1] Monetary field typed as float (must be Decimal): {rel}:{lineno}: {line.strip()}"
                    )

    # Validate JSON & YAML syntax of contracts
    contracts_dir = root / "contracts"
    if contracts_dir.exists():
        for cfile in sorted(contracts_dir.iterdir()):
            if cfile.suffix == ".json":
                try:
                    json.loads(cfile.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    violations.append(f"[CONTRACTS] Invalid JSON in {cfile.name}: {exc}")
            elif cfile.suffix in {".yaml", ".yml"}:
                try:
                    yaml.safe_load(cfile.read_text(encoding="utf-8"))
                except yaml.YAMLError as exc:
                    violations.append(f"[CONTRACTS] Invalid YAML in {cfile.name}: {exc}")

    return violations


def main() -> int:
    violations = check_governance()
    if violations:
        print("GOVERNANCE CHECK FAILED:")
        for v in violations:
            print(f"  - {v}")
        return 1
    print("GOVERNANCE CHECK PASSED: All 4 workspace rules and contract files verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
