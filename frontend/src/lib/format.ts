export function fmtDate(v?: string | null, withTime = false): string {
  if (!v) return "—";
  const d = new Date(v.length === 10 ? `${v}T00:00:00` : v);
  if (Number.isNaN(d.getTime())) return v;
  return withTime
    ? d.toLocaleString(undefined, { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "2-digit" });
}

export function relTime(v?: string | null): string {
  if (!v) return "never";
  const ms = Date.now() - new Date(v).getTime();
  const m = Math.round(ms / 60000);
  if (Math.abs(m) < 1) return "just now";
  if (Math.abs(m) < 60) return m > 0 ? `${m} min ago` : `in ${-m} min`;
  const h = Math.round(m / 60);
  if (Math.abs(h) < 48) return h > 0 ? `${h} h ago` : `in ${-h} h`;
  const d = Math.round(h / 24);
  return d > 0 ? `${d} d ago` : `in ${-d} d`;
}

export function daysUntil(v?: string | null): number | null {
  if (!v) return null;
  const d = new Date(`${v}T00:00:00`).getTime();
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d - today.getTime()) / 86400000);
}

export const pct = (v?: number | null, digits = 0) => (v === null || v === undefined ? "—" : `${v.toFixed(digits)}%`);

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export const label = (s?: string | null) => (s ? s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "—");

export const SEVERITY_ORDER = ["Critical", "High", "Medium", "Low", "Informational"] as const;
export const RISK_ORDER = ["Critical", "High", "Moderate", "Low"] as const;

/** Reserved status colours (always rendered with a text label, never colour alone). */
export const SEV_COLOR: Record<string, string> = {
  Critical: "#dc3c3d",
  High: "#f18a59",
  Medium: "#fbb315",
  Moderate: "#fbb315",
  Low: "#60a5fa",
  Informational: "#94a3b8",
};

export const STATUS_COLOR: Record<string, string> = {
  Compliant: "#0aac23",
  "Partially Compliant": "#fbb315",
  "Non-Compliant": "#dc3c3d",
  "Insufficient Evidence": "#a78bfa",
  "Not Assessed": "#94a3b8",
};

export const SERIES = { US: "#338ced", IN: "#e76624", third: "#00a888" };

export const ORIGIN_LABEL: Record<string, string> = {
  official_source: "Official source",
  verified_official_source: "Verified official source",
  verified_by_administrator: "Admin-verified upload",
  unverified_manual_upload: "Unverified manual upload",
  synthetic_demo: "Synthetic demo data",
  hypothetical_simulation: "Hypothetical simulation",
  user_upload: "User upload",
  user_created: "User created",
};
