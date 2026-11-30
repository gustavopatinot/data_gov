"""Colombian NIT normalization, official DIAN modulo-11 DV, and entity ID helpers."""

from __future__ import annotations

import re

from data_science.common import strip_accents

# Official DIAN prime weights (right-to-left) for modulo-11 check digit
DIAN_PRIMES: tuple[int, ...] = (3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71)


def normalize_nit(raw_nit: str) -> str:
    """Normalize a Colombian NIT string to its canonical base digits.

    Rules:
    - Always returns a string (never int) so leading zeros on canonical identifiers are preserved.
    - Strips check-digit suffix after '-' (e.g. '900.412.881-5' -> '900412881').
    - Removes dots, spaces, and non-digit separators.
    - Trims extraneous leading zero padding when length > 9 digits (e.g. '00900412881' -> '900412881')
      while preserving valid <= 9-digit canonical strings.
    """
    if raw_nit is None:
        raise ValueError("NIT cannot be None")
    text = str(raw_nit).strip()
    if not text:
        raise ValueError("NIT cannot be empty")

    # Remove explicit DV suffix after hyphen if present
    base_part = text.split("-", 1)[0]
    digits = "".join(ch for ch in base_part if ch.isdigit())
    if not digits:
        raise ValueError(f"No digits found in NIT: {raw_nit!r}")

    while len(digits) > 9 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def extract_raw_dv(raw_nit: str) -> str | None:
    """Extract explicit single-digit DV after '-' if present, else None."""
    text = str(raw_nit).strip()
    if "-" not in text:
        return None
    suffix = text.rsplit("-", 1)[1].strip()
    digits = "".join(ch for ch in suffix if ch.isdigit())
    if len(digits) == 1:
        return digits
    return None


def compute_dian_dv(nit_digits: str) -> str:
    """Compute official Colombian DIAN modulo-11 verification digit (Dígito de Verificación)."""
    canonical = normalize_nit(nit_digits)
    if len(canonical) > len(DIAN_PRIMES):
        raise ValueError(f"NIT exceeds maximum DIAN length of {len(DIAN_PRIMES)} digits: {canonical!r}")

    digits = [int(ch) for ch in canonical]
    total = sum(d * DIAN_PRIMES[idx] for idx, d in enumerate(reversed(digits)))
    remainder = total % 11
    return str(remainder if remainder in (0, 1) else 11 - remainder)


def validate_dian_dv(raw_nit: str, dv: str | None = None) -> bool:
    """Validate a Colombian NIT against the official DIAN modulo-11 check digit.

    If `dv` is explicitly passed, validates `normalize_nit(raw_nit)` against `dv`.
    Otherwise requires an explicit `'-<dv>'` suffix in `raw_nit`.
    """
    try:
        canonical = normalize_nit(raw_nit)
        if len(canonical) < 5 or len(canonical) > len(DIAN_PRIMES):
            return False
        provided_dv = dv.strip() if dv is not None else extract_raw_dv(raw_nit)
        if provided_dv is None or len(provided_dv) != 1 or not provided_dv.isdigit():
            return False
        return provided_dv == compute_dian_dv(canonical)
    except ValueError:
        return False


def make_entity_id(nit_canonical: str, entity_type: str) -> str:
    """Generate deterministic canonical entity_id: BUY-<nit> for buyers, ENT-<nit> otherwise."""
    clean_nit = normalize_nit(nit_canonical)
    prefix = "BUY" if entity_type.upper() == "BUYER" else "ENT"
    return f"{prefix}-{clean_nit}"


def normalize_entity_name(name: str) -> str:
    """Normalize Colombian company/entity legal names for probabilistic matching."""
    upper = strip_accents(str(name)).upper()
    # Collapse spaced acronyms like 'S A S' -> 'SAS', 'S.A.S.' -> 'SAS', 'S.A.' -> 'SA'
    upper = re.sub(r"\bS\s*\.?\s*A\s*\.?\s*S\.?\b", "SAS", upper)
    upper = re.sub(r"\bS\s*\.?\s*A\.?\b", "SA", upper)
    upper = re.sub(r"\bLIMITADA\b", "LTDA", upper)
    upper = re.sub(r"\bLTDA\.?\b", "LTDA", upper)
    upper = re.sub(r"[^A-Z0-9\s]+", " ", upper)
    return re.sub(r"\s+", " ", upper).strip()
