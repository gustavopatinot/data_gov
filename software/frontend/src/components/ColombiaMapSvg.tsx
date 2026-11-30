import { useMemo, useState } from "react";
import type { DepartmentMapMetric } from "../types/api";
import {
  decimalToCentavos,
  formatCompactCop,
  formatExactCop,
  ratioPercent,
} from "../utils/format";

interface ColombiaMapSvgProps {
  departments: DepartmentMapMetric[];
  selectedDepartment: string;
  onSelectDepartment: (departamento: string) => void;
}

interface DeptShape {
  code: string;
  name: string;
  shortLabel: string;
  d: string;
  cx: number;
  cy: number;
}

/**
 * Stylized editorial SVG choropleth geometry of Colombia's primary contracting
 * departments + surrounding territorial macro-regions in warm stone.
 */
const ACTIVE_DEPT_SHAPES: DeptShape[] = [
  {
    code: "08",
    name: "Atlántico",
    shortLabel: "ATL · 08",
    d: "M 186 58 L 210 54 L 214 78 L 194 84 L 182 72 Z",
    cx: 198,
    cy: 69,
  },
  {
    code: "13",
    name: "Bolívar",
    shortLabel: "BOL · 13",
    d: "M 172 78 L 194 84 L 214 78 L 222 115 L 212 162 L 194 166 L 188 128 L 170 105 Z",
    cx: 198,
    cy: 120,
  },
  {
    code: "05",
    name: "Antioquia",
    shortLabel: "ANT · 05",
    d: "M 128 148 L 166 144 L 194 166 L 204 202 L 174 226 L 138 220 L 122 184 Z",
    cx: 162,
    cy: 186,
  },
  {
    code: "68",
    name: "Santander",
    shortLabel: "SAN · 68",
    d: "M 204 166 L 236 164 L 254 190 L 246 226 L 212 228 L 204 202 Z",
    cx: 228,
    cy: 198,
  },
  {
    code: "25",
    name: "Cundinamarca",
    shortLabel: "CUN · 25",
    d: "M 196 232 L 238 228 L 252 254 L 242 292 L 204 294 L 190 264 Z",
    cx: 222,
    cy: 262,
  },
  {
    code: "11",
    name: "Bogotá D.C.",
    shortLabel: "BOG · 11",
    d: "M 212 254 L 232 254 L 234 276 L 214 278 Z",
    cx: 223,
    cy: 266,
  },
  {
    code: "76",
    name: "Valle del Cauca",
    shortLabel: "VAL · 76",
    d: "M 118 258 L 160 254 L 168 290 L 154 316 L 116 306 L 108 280 Z",
    cx: 140,
    cy: 285,
  },
];

const BACKGROUND_REGIONS: { id: string; label: string; d: string; lx: number; ly: number }[] = [
  {
    id: "caribe-norte",
    label: "Caribe Norte",
    d: "M 210 54 L 252 34 L 280 42 L 266 78 L 246 112 L 222 115 L 214 78 Z",
    lx: 248,
    ly: 74,
  },
  {
    id: "caribe-occ",
    label: "Córdoba / Sucre",
    d: "M 142 108 L 170 105 L 188 128 L 194 166 L 166 144 L 136 144 Z",
    lx: 162,
    ly: 132,
  },
  {
    id: "pacifico-norte",
    label: "Chocó",
    d: "M 98 156 L 128 148 L 122 184 L 138 220 L 126 254 L 100 244 L 92 198 Z",
    lx: 110,
    ly: 204,
  },
  {
    id: "norte-santander-boyaca",
    label: "Boyacá / N. Sant.",
    d: "M 222 115 L 264 118 L 284 168 L 282 222 L 246 226 L 254 190 L 236 164 L 212 162 Z",
    lx: 262,
    ly: 162,
  },
  {
    id: "eje-tolima",
    label: "Eje Cafetero / Tolima",
    d: "M 138 220 L 174 226 L 204 202 L 212 228 L 196 232 L 190 264 L 204 294 L 192 332 L 154 316 L 168 290 L 160 254 L 126 254 Z",
    lx: 175,
    ly: 254,
  },
  {
    id: "pacifico-sur",
    label: "Cauca / Nariño",
    d: "M 102 308 L 154 316 L 172 362 L 136 392 L 94 374 L 90 338 Z",
    lx: 132,
    ly: 356,
  },
  {
    id: "orinoquia",
    label: "Orinoquía",
    d: "M 252 226 L 348 214 L 382 254 L 372 316 L 286 324 L 242 292 L 252 254 Z",
    lx: 318,
    ly: 274,
  },
  {
    id: "amazonia",
    label: "Amazonía",
    d: "M 172 362 L 192 332 L 242 292 L 286 324 L 372 316 L 366 396 L 318 456 L 278 446 L 254 414 L 182 406 Z",
    lx: 278,
    ly: 378,
  },
];

function tealChoroplethFill(intensityPct: number, isSelected: boolean): string {
  if (isSelected) return "#0A3642";
  if (intensityPct <= 0) return "#EAE7DD";
  if (intensityPct < 20) return "#CFE2E6";
  if (intensityPct < 45) return "#8CBAC5";
  if (intensityPct < 75) return "#3D7E8F";
  return "#0F4C5C";
}

export function ColombiaMapSvg({
  departments,
  selectedDepartment,
  onSelectDepartment,
}: ColombiaMapSvgProps) {
  const [hoveredCode, setHoveredCode] = useState<string | null>(null);

  const byCode = useMemo(() => {
    const map = new Map<string, DepartmentMapMetric>();
    for (const d of departments) {
      map.set(d.codigo_departamento, d);
    }
    return map;
  }, [departments]);

  const maxSpend = useMemo(
    () =>
      departments.reduce((acc, d) => {
        const val = decimalToCentavos(d.total_value_cop);
        return val > acc ? val : acc;
      }, 0n),
    [departments]
  );

  const hoveredMetric = hoveredCode ? byCode.get(hoveredCode) : undefined;
  const hoveredShape = hoveredCode
    ? ACTIVE_DEPT_SHAPES.find((s) => s.code === hoveredCode)
    : undefined;

  return (
    <div className="map-card">
      <div className="map-svg-wrap">
        <svg
          viewBox="60 20 350 450"
          className="colombia-svg"
          role="img"
          aria-label="Mapa interactivo de gasto público y riesgo por departamento de Colombia"
        >
          {/* Subtle maritime frame & grid */}
          <rect x="60" y="20" width="350" height="450" fill="#F7F6F2" rx="4" />
          <text
            x="76"
            y="48"
            fontSize="9.5"
            fontFamily="IBM Plex Mono, monospace"
            fill="#9CA3AF"
            letterSpacing="0.06em"
          >
            MAR CARIBE
          </text>
          <text
            x="72"
            y="302"
            fontSize="8.5"
            fontFamily="IBM Plex Mono, monospace"
            fill="#9CA3AF"
            letterSpacing="0.06em"
            transform="rotate(-90 72 302)"
          >
            OCÉANO PACÍFICO
          </text>

          {/* Surrounding Colombian macro-regions in subtle warm stone */}
          {BACKGROUND_REGIONS.map((reg) => (
            <g key={reg.id}>
              <path
                d={reg.d}
                fill="#EDEAE1"
                stroke="#D8D3C6"
                strokeWidth="1"
              />
              <text
                x={reg.lx}
                y={reg.ly}
                textAnchor="middle"
                fontSize="8"
                fontFamily="IBM Plex Sans, sans-serif"
                fill="#9A9484"
              >
                {reg.label}
              </text>
            </g>
          ))}

          {/* Interactive Active Departments */}
          {ACTIVE_DEPT_SHAPES.map((shape) => {
            const metric = byCode.get(shape.code);
            const spendCentavos = metric ? decimalToCentavos(metric.total_value_cop) : 0n;
            const intensity = metric ? ratioPercent(spendCentavos, maxSpend) : 0;
            const isSelected = Boolean(
              selectedDepartment &&
                (selectedDepartment.toLowerCase() === shape.name.toLowerCase() ||
                  (metric &&
                    metric.departamento.toLowerCase() === selectedDepartment.toLowerCase()))
            );
            const isHovered = hoveredCode === shape.code;
            const fill = tealChoroplethFill(intensity, isSelected);
            const isDarkFill = isSelected || intensity >= 45;

            return (
              <g
                key={shape.code}
                className="map-dept-shape"
                style={{ cursor: metric ? "pointer" : "default" }}
                onMouseEnter={() => setHoveredCode(shape.code)}
                onMouseLeave={() => setHoveredCode(null)}
                onClick={() => {
                  const targetName = metric?.departamento ?? shape.name;
                  onSelectDepartment(isSelected ? "" : targetName);
                }}
              >
                <path
                  d={shape.d}
                  fill={fill}
                  stroke={isSelected ? "#111827" : isHovered ? "#0A3642" : "#FFFFFF"}
                  strokeWidth={isSelected ? 2.2 : isHovered ? 1.8 : 1.2}
                />
                <text
                  x={shape.cx}
                  y={shape.cy + 3}
                  textAnchor="middle"
                  fontSize={shape.code === "11" ? "7.5" : "8.5"}
                  fontWeight={700}
                  fontFamily="IBM Plex Mono, monospace"
                  fill={isDarkFill ? "#FFFFFF" : "#111827"}
                  pointerEvents="none"
                >
                  {shape.code}
                </text>
                {metric && metric.flags_count > 0 && (
                  <circle
                    cx={shape.cx + (shape.code === "11" ? 9 : 13)}
                    cy={shape.cy - (shape.code === "11" ? 6 : 9)}
                    r="4.2"
                    fill="#B91C1C"
                    stroke="#FFFFFF"
                    strokeWidth="1.2"
                    pointerEvents="none"
                  />
                )}
              </g>
            );
          })}
        </svg>

        {/* Interactive Hover Tooltip / Detail Strip */}
        <div className="map-tooltip-box">
          {hoveredShape ? (
            hoveredMetric ? (
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <span style={{ fontWeight: 700, fontSize: 13 }}>
                    {hoveredMetric.departamento}
                  </span>
                  <span className="badge badge-teal mono">
                    DIVIPOLA {hoveredMetric.codigo_departamento}
                  </span>
                </div>
                <div className="mono" style={{ fontSize: 12, marginTop: 4, color: "var(--accent-teal)", fontWeight: 600 }}>
                  {formatExactCop(hoveredMetric.total_value_cop)}
                </div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 2 }}>
                  {hoveredMetric.contracts} contrato(s) ·{" "}
                  <span style={{ color: hoveredMetric.flags_count > 0 ? "var(--sev-critical)" : "var(--status-ok)" }}>
                    {hoveredMetric.flags_count} alerta(s)
                  </span>{" "}
                  · Buena Contratación {hoveredMetric.good_procurement_score}/100
                </div>
              </div>
            ) : (
              <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                <strong>{hoveredShape.name}</strong> (DIVIPOLA {hoveredShape.code}): sin contratos registrados en el filtro actual.
              </div>
            )
          ) : (
            <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
              Pase el cursor o haga clic en un departamento (código DIVIPOLA) para filtrar el Explorador del Gasto. Los puntos rojos indican alertas Ley 80/1150 activas.
            </div>
          )}
        </div>
      </div>

      {/* Legend & Quick Chips */}
      <div className="map-legend-row">
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "var(--ink-secondary)" }}>
          <span>Menor gasto</span>
          <span className="map-swatch" style={{ background: "#CFE2E6" }} />
          <span className="map-swatch" style={{ background: "#8CBAC5" }} />
          <span className="map-swatch" style={{ background: "#3D7E8F" }} />
          <span className="map-swatch" style={{ background: "#0F4C5C" }} />
          <span>Mayor gasto</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "var(--ink-secondary)" }}>
          <span style={{ width: 8, height: 8, borderRadius: 99, background: "#B91C1C", display: "inline-block" }} />
          <span>Con alertas</span>
        </div>
      </div>

      {departments.length > 0 && (
        <div className="map-dept-chips">
          {departments.map((d) => {
            const active = selectedDepartment.toLowerCase() === d.departamento.toLowerCase();
            return (
              <button
                key={d.codigo_departamento}
                type="button"
                className={`pill-btn ${active ? "active" : ""}`}
                onClick={() => onSelectDepartment(active ? "" : d.departamento)}
                title={`${d.departamento} · Exacto ${formatExactCop(d.total_value_cop)} · Score ${d.good_procurement_score}`}
              >
                <span className="mono">{d.codigo_departamento}</span> {d.departamento} ·{" "}
                <span className="mono">{formatCompactCop(d.total_value_cop)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
