import { severityLabel } from "../utils/format";

interface SeverityBadgeProps {
  severity: string;
  count?: number;
}

export function SeverityBadge({ severity, count }: SeverityBadgeProps) {
  const norm = (severity || "NONE").toUpperCase();
  const cls =
    norm === "CRITICAL"
      ? "badge badge-critical"
      : norm === "HIGH"
        ? "badge badge-high"
        : norm === "MEDIUM"
          ? "badge badge-medium"
          : norm === "LOW"
            ? "badge badge-low"
            : "badge badge-none";

  return (
    <span className={cls}>
      {severityLabel(norm)}
      {typeof count === "number" && count > 0 ? ` (${count})` : ""}
    </span>
  );
}
