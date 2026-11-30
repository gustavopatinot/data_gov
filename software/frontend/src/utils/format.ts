/**
 * Exact decimal-string formatting utilities for Colombian Pesos (COP).
 * Uses pure string & BigInt operations — NEVER parseFloat/Number on monetary values.
 */

import type { DecimalString } from "../types/api";

/** Parse exact DECIMAL(18,2) string into integer centavos (BigInt) for exact comparisons/ratios. */
export function decimalToCentavos(value: DecimalString | undefined | null): bigint {
  if (!value) return 0n;
  const trimmed = value.trim();
  const negative = trimmed.startsWith("-");
  const unsigned = negative ? trimmed.slice(1) : trimmed;
  const [intPart = "0", fracPart = "00"] = unsigned.split(".");
  const cleanInt = intPart.replace(/[^0-9]/g, "") || "0";
  const cleanFrac = fracPart.replace(/[^0-9]/g, "").padEnd(2, "0").slice(0, 2);
  const centavos = BigInt(cleanInt) * 100n + BigInt(cleanFrac);
  return negative ? -centavos : centavos;
}

/**
 * Format exact DECIMAL(18,2) string into Colombian institutional COP notation:
 * "450000000.00" -> "$ 450.000.000,00"
 */
export function formatExactCop(value: DecimalString | undefined | null): string {
  if (!value) return "$ 0,00";
  const trimmed = value.trim();
  const negative = trimmed.startsWith("-");
  const unsigned = negative ? trimmed.slice(1) : trimmed;
  const [intRaw = "0", fracRaw = "00"] = unsigned.split(".");
  const intDigits = intRaw.replace(/[^0-9]/g, "") || "0";
  const fracDigits = fracRaw.replace(/[^0-9]/g, "").padEnd(2, "0").slice(0, 2);
  const grouped = intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${negative ? "-" : ""}$ ${grouped},${fracDigits}`;
}

/**
 * Compact exact-scale label for chart axis / KPI sub-readout (keeps exact tooltip separately).
 * Uses BigInt division so no floating-point precision loss occurs on large COP totals.
 */
export function formatCompactCop(value: DecimalString | undefined | null): string {
  const centavos = decimalToCentavos(value);
  const sign = centavos < 0n ? "-" : "";
  const absPesos = (centavos < 0n ? -centavos : centavos) / 100n;

  if (absPesos >= 1_000_000_000_000n) {
    const whole = absPesos / 1_000_000_000_000n;
    const rem = (absPesos % 1_000_000_000_000n) / 10_000_000_000n;
    return `${sign}$ ${whole.toString()},${rem.toString().padStart(2, "0")} B`;
  }
  if (absPesos >= 1_000_000_000n) {
    const whole = absPesos / 1_000_000_000n;
    const rem = (absPesos % 1_000_000_000n) / 10_000_000n;
    return `${sign}$ ${whole.toString()},${rem.toString().padStart(2, "0")} MM`;
  }
  if (absPesos >= 1_000_000n) {
    const whole = absPesos / 1_000_000n;
    const rem = (absPesos % 1_000_000n) / 100_000n;
    return `${sign}$ ${whole.toString()},${rem.toString()} M`;
  }
  return formatExactCop(value);
}

/** Compute exact percentage bar width [0..100] from two BigInt centavo values. */
export function ratioPercent(part: bigint, total: bigint): number {
  if (total <= 0n || part <= 0n) return 0;
  const scaled = (part * 10000n) / total;
  return Math.min(100, Number(scaled) / 100);
}

export function shortHash(hash: string | undefined | null): string {
  if (!hash) return "—";
  if (hash.length <= 16) return hash;
  return `${hash.slice(0, 10)}…${hash.slice(-6)}`;
}

export function severityLabel(severity: string): string {
  switch (severity.toUpperCase()) {
    case "CRITICAL":
      return "Crítica";
    case "HIGH":
      return "Alta";
    case "MEDIUM":
      return "Media";
    case "LOW":
      return "Baja";
    default:
      return "Sin alerta";
  }
}

export function entityTypeLabel(entityType: string): string {
  switch (entityType.toUpperCase()) {
    case "BUYER":
      return "Entidad Estatal";
    case "CONSORTIUM_UT":
      return "Consorcio / UT";
    case "SUPPLIER":
      return "Contratista";
    case "MUNICIPALITY":
      return "Municipio DIVIPOLA";
    case "UNSPSC_SECTOR":
      return "Sector UNSPSC";
    case "PACO_SANCTION":
      return "Sanción PACO/SIRI";
    default:
      return entityType;
  }
}

export function hhiTierLabel(tier: string): string {
  switch (tier.toUpperCase()) {
    case "HIGH_CONCENTRATION":
      return "Alta Concentración";
    case "MODERATE_CONCENTRATION":
      return "Concentración Moderada";
    case "COMPETITIVE":
      return "Mercado Competitivo";
    default:
      return tier;
  }
}

/** Exact numeric parser for non-monetary score/percentage display bars [0..100] */
export function scoreToPercent(value: DecimalString | undefined | null): number {
  const centi = decimalToCentavos(value);
  const clamped = centi < 0n ? 0n : centi > 10000n ? 10000n : centi;
  return Number(clamped) / 100;
}

