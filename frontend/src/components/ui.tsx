"use client";

import clsx from "clsx";
import { AlertTriangle, Inbox, Loader2, X } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { ReactNode, useEffect, useId } from "react";
import { ORIGIN_LABEL, SEV_COLOR, STATUS_COLOR, label } from "@/lib/format";

export function Card({ title, actions, children, className, subtitle, pad = true }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; subtitle?: ReactNode; pad?: boolean;
}) {
  return (
    <section className={clsx("panel", className)}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div>
            {title && <h2 className="text-sm font-semibold tracking-wide text-text">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-text-3">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={clsx(pad && "p-4")}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions, icon }: { title: string; subtitle?: ReactNode; actions?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="flex items-center gap-3">
        {icon && <div className="grid h-10 w-10 place-items-center rounded-xl border border-line bg-ink-800 text-cyan">{icon}</div>}
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          {subtitle && <p className="mt-0.5 text-sm text-text-2">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "ai"; size?: "sm" | "md"; loading?: boolean; icon?: ReactNode;
};
export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...rest }: BtnProps) {
  const styles = {
    primary: "bg-cyan text-ink-950 hover:bg-cyan/90 font-semibold",
    secondary: "border border-line-strong bg-ink-700 text-text hover:bg-ink-600",
    ghost: "text-text-2 hover:bg-ink-700 hover:text-text",
    danger: "border border-sev-critical/50 bg-sev-critical/15 text-[#ffb4b4] hover:bg-sev-critical/25",
    ai: "border border-violet/40 bg-violet/15 text-[#d9ccff] hover:bg-violet/25",
  }[variant];
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={clsx("inline-flex items-center justify-center gap-1.5 rounded-lg transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm", styles, className)}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function Field({ label: lab, children, hint, error }: { label: string; children: ReactNode; hint?: string; error?: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-text-3">{lab}</span>
      {children}
      {hint && !error && <span className="mt-1 block text-xs text-text-3">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-[#ff9c9c]" role="alert">{error}</span>}
    </label>
  );
}

const inputCls = "w-full rounded-lg border border-line-strong bg-ink-900 px-3 py-2 text-sm text-text placeholder:text-text-3 focus:border-cyan focus:outline-none";
export const Input = (p: React.InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={clsx(inputCls, p.className)} />;
export const Textarea = (p: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={clsx(inputCls, p.className)} />;
export function Select({ options, className, placeholder, ...p }: React.SelectHTMLAttributes<HTMLSelectElement> & {
  options: (string | { value: string | number; label: string })[]; placeholder?: string;
}) {
  return (
    <select {...p} className={clsx(inputCls, "pr-8", className)}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => typeof o === "string"
        ? <option key={o} value={o}>{o}</option>
        : <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function Badge({ children, color, className, title }: { children: ReactNode; color?: string; className?: string; title?: string }) {
  return (
    <span title={title} className={clsx("inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-4", className)}
      style={color ? { borderColor: `${color}66`, background: `${color}1f`, color: "#e6ecf5" } : undefined}>
      {color && <span className="h-1.5 w-1.5 rounded-full" style={{ background: color }} aria-hidden />}
      {children}
    </span>
  );
}

export const SeverityBadge = ({ level }: { level?: string | null }) =>
  level ? <Badge color={SEV_COLOR[level] ?? "#94a3b8"}>{level}</Badge> : <span className="text-text-3">—</span>;
export const StatusBadge = ({ status }: { status?: string | null }) => {
  if (!status) return <span className="text-text-3">—</span>;
  const base = status.replace(" (pending review)", "");
  return <Badge color={STATUS_COLOR[base] ?? "#94a3b8"}>{status}</Badge>;
};
export const OriginBadge = ({ origin }: { origin?: string | null }) => {
  if (!origin) return null;
  const c = origin.includes("synthetic") ? "#a78bfa" : origin.includes("hypothetical") ? "#f18a59"
    : origin.includes("unverified") ? "#fbb315" : origin.includes("official") || origin.includes("verified") ? "#0aac23" : "#94a3b8";
  return <Badge color={c} title="Data provenance">{ORIGIN_LABEL[origin] ?? label(origin)}</Badge>;
};
export const JurisdictionBadge = ({ j }: { j?: string }) =>
  j ? <Badge color={j === "US" ? "#338ced" : "#e76624"}>{j === "US" ? "United States" : j === "IN" ? "India" : j}</Badge> : null;

export function Stat({ label: lab, value, sub, accent, icon }: { label: string; value: ReactNode; sub?: ReactNode; accent?: string; icon?: ReactNode }) {
  return (
    <div className="panel relative overflow-hidden p-4">
      <div className="absolute inset-x-0 top-0 h-0.5" style={{ background: accent ?? "var(--color-cyan)", opacity: 0.7 }} />
      <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-text-3">
        <span>{lab}</span>{icon}
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{value}</div>
      {sub && <div className="mt-1 text-xs text-text-2">{sub}</div>}
    </div>
  );
}

export function Loading({ label: lab = "Loading…", rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="space-y-2">
      <span className="sr-only">{lab}</span>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-9 animate-pulse rounded-lg bg-ink-700/60" style={{ opacity: 1 - i * 0.15 }} />
      ))}
    </div>
  );
}

export function EmptyState({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-10 text-center">
      <div className="text-text-3">{icon ?? <Inbox className="h-8 w-8" aria-hidden />}</div>
      <p className="text-sm font-medium text-text-2">{title}</p>
      {children && <div className="max-w-md text-xs text-text-3">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-sev-critical/40 bg-sev-critical/10 px-3 py-2.5 text-sm">
      <span className="flex items-center gap-2 text-[#ffc2c2]"><AlertTriangle className="h-4 w-4" aria-hidden />{msg}</span>
      {retry && <Button size="sm" variant="ghost" onClick={retry}>Retry</Button>}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide, footer }: {
  open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean; footer?: ReactNode;
}) {
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
          <motion.div role="dialog" aria-modal="true" aria-labelledby={id}
            className={clsx("panel max-h-[88vh] w-full overflow-hidden", wide ? "max-w-4xl" : "max-w-lg")}
            initial={{ y: 12, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 12, opacity: 0 }}
            onMouseDown={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <h3 id={id} className="text-sm font-semibold">{title}</h3>
              <button onClick={onClose} aria-label="Close" className="rounded p-1 text-text-3 hover:bg-ink-700 hover:text-text"><X className="h-4 w-4" /></button>
            </div>
            <div className="scroll-thin max-h-[70vh] overflow-y-auto p-4">{children}</div>
            {footer && <div className="flex justify-end gap-2 border-t border-line px-4 py-3">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="mb-4 flex flex-wrap gap-1 border-b border-line">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={clsx("-mb-px border-b-2 px-3 py-2 text-sm transition",
            value === t.id ? "border-cyan text-text" : "border-transparent text-text-3 hover:text-text-2")}>
          {t.label}{t.count !== undefined && <span className="ml-1.5 rounded bg-ink-700 px-1.5 text-[11px] text-text-2">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: boolean }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-line text-left text-[11px] uppercase tracking-wider text-text-3">
            {head.map((h, i) => <th key={i} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-line/60 [&>tr:hover]:bg-ink-700/40 [&_td]:px-3 [&_td]:py-2.5 [&_td]:align-top">
          {children}
        </tbody>
      </table>
      {empty && <EmptyState title="No records match the current filters" />}
    </div>
  );
}

export function Pager({ page, pages, onPage, total }: { page: number; pages: number; total: number; onPage: (p: number) => void }) {
  if (pages <= 1) return <p className="mt-3 text-xs text-text-3">{total} record(s)</p>;
  return (
    <div className="mt-3 flex items-center justify-between text-xs text-text-3">
      <span>{total} records · page {page} of {pages}</span>
      <div className="flex gap-1">
        <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <Button size="sm" variant="ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </div>
  );
}

export function Disclaimer({ children }: { children?: ReactNode }) {
  return (
    <p className="rounded-lg border border-line bg-ink-900/60 px-3 py-2 text-[11px] leading-relaxed text-text-3">
      {children ?? "Decision support only — not legal advice, regulatory approval or compliance certification. Verify against the official source and obtain qualified review."}
    </p>
  );
}

export function Meter({ value, color }: { value: number; color?: string }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink-700" role="meter" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: color ?? "var(--color-cyan)" }} />
    </div>
  );
}
