"use client";

import { Plus, ShieldAlert } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR from "swr";
import { RiskHeatmap } from "@/components/charts";
import { Can, useSession, useToast } from "@/components/providers";
import {
  Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, Loading, Modal, OriginBadge, PageHeader, Pager, Select, SeverityBadge,
  Table, Tabs, Textarea,
} from "@/components/ui";
import { api, qs } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { fmtDate, label, RISK_ORDER, SEV_COLOR } from "@/lib/format";
import type { Risk, User } from "@/lib/types";

type Tab = "register" | "heatmap" | "method" | "model";
type Config = { scale_max: number; bands: { min: number; label: string }[]; residual: { likelihood_reduction_weight: number; impact_reduction_weight: number }; finding_likelihood: Record<string, number>; missing_element_likelihood_step: number; categories: string[]; topic_to_category: Record<string, string> };

export default function RiskPage() {
  return <Suspense fallback={<Loading rows={8} />}><Inner /></Suspense>;
}

function Inner() {
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as Tab) || "register";
  const [creating, setCreating] = useState(false);
  return (
    <div>
      <PageHeader title="Risk Intelligence" icon={<ShieldAlert className="h-5 w-5" />}
        subtitle="Transparent likelihood × impact scoring (1–5 scales) with inherent and residual risk"
        actions={<Can perm="risks:manage"><Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New risk</Button></Can>} />
      <Tabs<Tab> value={tab} onChange={(t) => router.replace(`/risk?tab=${t}`)} tabs={[
        { id: "register", label: "Risk register" }, { id: "heatmap", label: "Heatmaps" }, { id: "method", label: "Methodology & configuration" }, { id: "model", label: "Prioritisation model (experimental)" },
      ]} />
      {tab === "register" && <Register focus={sp.get("risk")} creating={creating} setCreating={setCreating} />}
      {tab === "heatmap" && <Heatmaps />}
      {tab === "method" && <Method />}
      {tab === "model" && <ModelReport />}
      {tab !== "register" && <NewRisk open={creating} onClose={() => setCreating(false)} onSaved={() => router.replace("/risk?tab=register")} />}
    </div>
  );
}

function Register({ focus, creating, setCreating }: { focus: string | null; creating: boolean; setCreating: (v: boolean) => void }) {
  const [f, setF] = useState({ q: "", rating: "", status: "open,mitigating,accepted", category: "" });
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<number | null>(focus ? Number(focus) : null);
  const { data, error, isLoading, mutate } = useSWR<Paged<Risk>>(`/risks${qs({ ...f, page, page_size: 25 })}`);
  const { data: cfg } = useSWR<{ config: Config }>("/risks/config");
  const set = (k: keyof typeof f, v: string) => { setF((x) => ({ ...x, [k]: v })); setPage(1); };
  return (
    <Card pad={false}>
      <div className="flex flex-wrap gap-2 border-b border-line p-3">
        <Input aria-label="Search risks" placeholder="Search title…" value={f.q} onChange={(e) => set("q", e.target.value)} className="max-w-xs" />
        <Select aria-label="Residual rating" className="w-40" value={f.rating} onChange={(e) => set("rating", e.target.value)} placeholder="Any rating" options={[...RISK_ORDER]} />
        <Select aria-label="Category" className="w-48" value={f.category} onChange={(e) => set("category", e.target.value)} placeholder="Any category" options={cfg?.config.categories ?? []} />
        <Select aria-label="Status" className="w-48" value={f.status} onChange={(e) => set("status", e.target.value)} options={[{ value: "open,mitigating,accepted", label: "Not closed" }, { value: "", label: "All" }, "open", "mitigating", "accepted", "closed"]} />
      </div>
      <div className="p-3">
        {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={8} /> : (
          <>
            <Table head={["Risk", "Category", "Inherent", "Controls", "Residual", "Owner", "Status"]} empty={!data.items.length}>
              {data.items.map((r) => (
                <tr key={r.id} className="cursor-pointer" onClick={() => setSel(r.id)}>
                  <td className="max-w-md"><div className="font-mono text-[11px] text-text-3">{r.code}</div><div className="text-sm">{r.title}</div><OriginBadge origin={r.data_origin} /></td>
                  <td className="text-xs">{r.category}</td>
                  <td className="whitespace-nowrap text-xs">L{r.likelihood}×I{r.impact} = <b>{r.inherent_score}</b><div><SeverityBadge level={r.inherent_rating} /></div></td>
                  <td className="text-xs tabular-nums">{Math.round(r.control_effectiveness * 100)}%</td>
                  <td className="whitespace-nowrap text-xs">L{r.residual_likelihood}×I{r.residual_impact} = <b>{r.residual_score}</b><div><SeverityBadge level={r.residual_rating} /></div></td>
                  <td className="text-xs">{r.owner ?? "—"}</td>
                  <td><Badge>{label(r.status)}</Badge></td>
                </tr>
              ))}
            </Table>
            <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      <RiskModal key={sel ?? "none"} id={sel} onClose={() => setSel(null)} onSaved={() => mutate()} />
      <NewRisk open={creating} onClose={() => setCreating(false)} onSaved={() => mutate()} />
    </Card>
  );
}

function RiskModal({ id, onClose, onSaved }: { id: number | null; onClose: () => void; onSaved: () => void }) {
  const { data: r, mutate } = useSWR<Risk>(id ? `/risks/${id}` : null);
  const { can } = useSession();
  const { data: users } = useSWR<User[]>(id && can("obligations:read") ? "/admin/users" : null);
  const { run, busy } = useAction();
  type Form = { likelihood: number; impact: number; control_effectiveness: number; status: string; owner_id: string; mitigation: string; rationale: string };
  // Local edits override the server copy; cleared after a save so the form shows fresh data.
  const [draft, setForm] = useState<Form | null>(null);
  const form: Form = draft ?? (r
    ? { likelihood: r.likelihood, impact: r.impact, control_effectiveness: r.control_effectiveness, status: r.status, owner_id: r.owner_id ? String(r.owner_id) : "", mitigation: r.mitigation ?? "", rationale: "" }
    : { likelihood: 3, impact: 3, control_effectiveness: 0, status: "open", owner_id: "", mitigation: "", rationale: "" });
  if (!id) return null;
  const save = async () => {
    if (!r) return;
    const body: Record<string, unknown> = { rationale: form.rationale, mitigation: form.mitigation };
    if (form.likelihood !== r.likelihood) body.likelihood = form.likelihood;
    if (form.impact !== r.impact) body.impact = form.impact;
    if (form.control_effectiveness !== r.control_effectiveness) body.control_effectiveness = form.control_effectiveness;
    if (form.status !== r.status) body.status = form.status;
    if (form.owner_id && Number(form.owner_id) !== r.owner_id) body.owner_id = Number(form.owner_id);
    const ok = await run("s", () => api.patch(`/risks/${r.id}`, body), "Risk updated (previous scores kept in history)");
    if (ok) { setForm(null); mutate(); onSaved(); }
  };
  const editable = can("risks:manage");
  return (
    <Modal open onClose={onClose} title={r ? `${r.code} — ${r.title}` : "Risk"} wide
      footer={editable && r ? <><Button variant="ghost" onClick={onClose}>Close</Button><Button variant="primary" loading={busy === "s"} disabled={form.status === "accepted" && r.status !== "accepted" && !form.rationale.trim()} onClick={save}>Save</Button></> : undefined}>
      {!r ? <Loading rows={6} /> : (
        <div className="space-y-4 text-sm">
          {r.description && <p className="whitespace-pre-line text-text-2">{r.description}</p>}
          <div className="grid gap-3 md:grid-cols-3">
            <div className="panel p-3"><div className="text-[11px] uppercase tracking-wider text-text-3">Inherent</div><div className="mt-1 text-lg font-semibold">L{r.likelihood} × I{r.impact} = {r.inherent_score}</div><SeverityBadge level={r.inherent_rating} /></div>
            <div className="panel p-3"><div className="text-[11px] uppercase tracking-wider text-text-3">Control effectiveness</div><div className="mt-1 text-lg font-semibold">{Math.round(r.control_effectiveness * 100)}%</div></div>
            <div className="panel p-3"><div className="text-[11px] uppercase tracking-wider text-text-3">Residual</div><div className="mt-1 text-lg font-semibold">L{r.residual_likelihood} × I{r.residual_impact} = {r.residual_score}</div><SeverityBadge level={r.residual_rating} /></div>
          </div>
          {r.explanation && (
            <section>
              <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Score explanation</h4>
              <p className="text-xs text-text-3">{String(r.explanation.formula ?? "")}</p>
              <ul className="mt-1 text-xs text-text-2">{((r.explanation.factors as Record<string, unknown>[]) ?? []).map((x, i) => <li key={i}>{label(String(x.factor ?? ""))}: {String(x.value ?? x.detail ?? "")}{x.effect ? ` → ${String(x.effect)}` : ""}</li>)}</ul>
            </section>
          )}
          {editable && (
            <fieldset className="grid gap-3 md:grid-cols-3">
              <Field label="Likelihood (1–5)"><Select value={form.likelihood} onChange={(e) => setForm({ ...form, likelihood: Number(e.target.value) })} options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} /></Field>
              <Field label="Impact (1–5)"><Select value={form.impact} onChange={(e) => setForm({ ...form, impact: Number(e.target.value) })} options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} /></Field>
              <Field label={`Control effectiveness: ${Math.round(form.control_effectiveness * 100)}%`}><input type="range" min={0} max={1} step={0.05} value={form.control_effectiveness} onChange={(e) => setForm({ ...form, control_effectiveness: Number(e.target.value) })} className="w-full accent-cyan" /></Field>
              <Field label="Status"><Select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} options={["open", "mitigating", "accepted", "closed"]} /></Field>
              <Field label="Owner"><Select value={form.owner_id} onChange={(e) => setForm({ ...form, owner_id: e.target.value })} placeholder="—" options={(users ?? []).map((u) => ({ value: u.id, label: u.full_name }))} /></Field>
              <div className="md:col-span-3"><Field label="Mitigation plan"><Textarea rows={2} value={form.mitigation} onChange={(e) => setForm({ ...form, mitigation: e.target.value })} /></Field></div>
              <div className="md:col-span-3"><Field label={form.status === "accepted" && r.status !== "accepted" ? "Rationale (required to accept a risk)" : "Rationale for change"}><Textarea rows={2} value={form.rationale} onChange={(e) => setForm({ ...form, rationale: e.target.value })} /></Field></div>
            </fieldset>
          )}
          {!!r.history?.length && (
            <section>
              <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Score history</h4>
              <ul className="space-y-0.5 text-xs text-text-2">{r.history.map((h, i) => <li key={i}>{fmtDate(h.at, true)} · {String(h.by ?? "system")}: inherent {h.inherent} → {h.new_inherent}, residual {h.residual} → {h.new_residual}</li>)}</ul>
            </section>
          )}
          <p className="text-xs text-text-3">Model {r.model_version ?? "—"} · created {fmtDate(r.created_at)} · updated {fmtDate(r.updated_at, true)}{r.finding_id ? ` · from finding #${r.finding_id}` : ""}</p>
        </div>
      )}
    </Modal>
  );
}

function NewRisk({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const { data: cfg } = useSWR<{ config: Config }>(open ? "/risks/config" : null);
  const { data: users } = useSWR<User[]>(open ? "/admin/users" : null);
  const { run, busy } = useAction();
  const [f, setF] = useState({ title: "", description: "", category: "", likelihood: 3, impact: 3, control_effectiveness: 0, owner_id: "", mitigation: "" });
  const submit = async () => {
    const r = await run("c", () => api.post("/risks", { ...f, owner_id: f.owner_id ? Number(f.owner_id) : null }), "Risk created");
    if (r) { onSaved(); onClose(); setF({ title: "", description: "", category: "", likelihood: 3, impact: 3, control_effectiveness: 0, owner_id: "", mitigation: "" }); }
  };
  const score = f.likelihood * f.impact;
  const band = cfg?.config.bands.find((b) => score >= b.min)?.label;
  return (
    <Modal open={open} onClose={onClose} title="New risk" wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={f.title.length < 3 || !f.category} loading={busy === "c"} onClick={submit}>Create risk</Button></>}>
      <div className="grid gap-3 md:grid-cols-3">
        <div className="md:col-span-2"><Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field></div>
        <Field label="Category"><Select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} placeholder="Select…" options={cfg?.config.categories ?? []} /></Field>
        <div className="md:col-span-3"><Field label="Description"><Textarea rows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field></div>
        <Field label="Likelihood (1–5)"><Select value={f.likelihood} onChange={(e) => setF({ ...f, likelihood: Number(e.target.value) })} options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} /></Field>
        <Field label="Impact (1–5)"><Select value={f.impact} onChange={(e) => setF({ ...f, impact: Number(e.target.value) })} options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} /></Field>
        <Field label={`Control effectiveness: ${Math.round(f.control_effectiveness * 100)}%`}><input type="range" min={0} max={1} step={0.05} value={f.control_effectiveness} onChange={(e) => setF({ ...f, control_effectiveness: Number(e.target.value) })} className="w-full accent-cyan" /></Field>
        <Field label="Owner"><Select value={f.owner_id} onChange={(e) => setF({ ...f, owner_id: e.target.value })} placeholder="—" options={(users ?? []).map((u) => ({ value: u.id, label: u.full_name }))} /></Field>
        <div className="md:col-span-2"><Field label="Mitigation"><Input value={f.mitigation} onChange={(e) => setF({ ...f, mitigation: e.target.value })} /></Field></div>
      </div>
      <p className="mt-3 text-sm">Inherent score preview: <b>{score}</b> {band && <SeverityBadge level={band} />} <span className="text-xs text-text-3">(residual is computed server-side from control effectiveness)</span></p>
    </Modal>
  );
}

function Heatmaps() {
  const { data, error, isLoading } = useSWR<{ inherent: number[][]; residual: number[][]; by_category: { category: string; count: number; avg_inherent: number; avg_residual: number }[] }>("/risks/heatmap");
  if (error) return <ErrorState error={error} />;
  if (isLoading || !data) return <Loading rows={8} />;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Inherent risk" subtitle="Before controls · open risks"><RiskHeatmap grid={data.inherent} title="Inherent risk heatmap" /></Card>
        <Card title="Residual risk" subtitle="After control effectiveness · open risks"><RiskHeatmap grid={data.residual} title="Residual risk heatmap" /></Card>
      </div>
      <Card title="By category" pad={false}><div className="p-3">
        <Table head={["Category", "Risks", "Avg inherent", "Avg residual", "Reduction"]} empty={!data.by_category.length}>
          {data.by_category.map((c) => (
            <tr key={c.category}><td>{c.category}</td><td className="tabular-nums">{c.count}</td><td className="tabular-nums">{c.avg_inherent}</td>
              <td className="tabular-nums">{c.avg_residual}</td><td className="tabular-nums text-text-2">{c.avg_inherent ? Math.round(100 * (1 - c.avg_residual / c.avg_inherent)) : 0}%</td></tr>
          ))}
        </Table>
      </div></Card>
    </div>
  );
}

function Method() {
  const { data, error, isLoading, mutate } = useSWR<{ config: Config; defaults: Config; customised: boolean }>("/risks/config");
  const { can } = useSession();
  const { run, busy } = useAction();
  const toast = useToast();
  // Unsaved edits (null = show the stored configuration).
  const [bandsDraft, setBands] = useState<{ min: number; label: string }[] | null>(null);
  const [lwDraft, setLw] = useState<number | null>(null);
  const [iwDraft, setIw] = useState<number | null>(null);
  const bands = bandsDraft ?? data?.config.bands ?? [];
  const lw = lwDraft ?? data?.config.residual.likelihood_reduction_weight ?? 0.8;
  const iw = iwDraft ?? data?.config.residual.impact_reduction_weight ?? 0.3;
  if (error) return <ErrorState error={error} />;
  if (isLoading || !data) return <Loading rows={6} />;
  const editable = can("risk_config:manage");
  const save = async (body: Record<string, unknown>) => {
    const r = await run("save", () => api.put<{ rescored: number }>("/risks/config", body));
    if (r) { setBands(null); setLw(null); setIw(null); mutate(); toast("success", `Configuration saved. ${r.rescored} open risk(s) re-scored; previous scores kept in each risk's history.`); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Scoring methodology">
        <div className="space-y-3 text-sm leading-relaxed text-text-2">
          <p><b className="text-text">Inherent risk</b> = Likelihood (1–5) × Impact (1–5), range 1–25.</p>
          <p><b className="text-text">Residual risk</b> = L′ × I′ where L′ = L − (L − 1) × {lw} × CE and I′ = I − (I − 1) × {iw} × CE (CE = control effectiveness, 0–100%), each rounded and clamped to 1–5.</p>
          <p><b className="text-text">From assessment findings:</b> base likelihood comes from the finding status ({Object.entries(data.config.finding_likelihood).map(([k, v]) => `${k} ${v}`).join(", ")}), +{data.config.missing_element_likelihood_step} per missing element; impact = the regulatory topic’s criticality; documented-control match strength counts as at most 60% control effectiveness.</p>
          <div className="flex flex-wrap gap-2">{data.config.bands.map((b, i) => {
            const hi = i === 0 ? data.config.scale_max ** 2 : data.config.bands[i - 1].min - 1;
            return <Badge key={b.label} color={SEV_COLOR[b.label]}>{b.label}: {b.min}–{hi}</Badge>;
          })}</div>
          <p className="text-xs text-text-3">{data.customised ? "Organisation-specific configuration in effect." : "Default project methodology in effect."} This is a configurable project methodology, not a regulator-prescribed formula.</p>
        </div>
      </Card>
      <Card title="Configuration" subtitle={editable ? "Changes re-score all open risks (history retained)" : "Read-only — requires risk configuration permission"}>
        <fieldset disabled={!editable} className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            {bands.map((b, i) => (
              <Field key={b.label} label={`${b.label} starts at`}><Input type="number" min={1} max={25} value={b.min} onChange={(e) => setBands(bands.map((x, j) => (j === i ? { ...x, min: Number(e.target.value) } : x)))} /></Field>
            ))}
          </div>
          <Field label={`Likelihood reduction weight: ${lw}`}><input type="range" min={0} max={1} step={0.05} value={lw} onChange={(e) => setLw(Number(e.target.value))} className="w-full accent-cyan" /></Field>
          <Field label={`Impact reduction weight: ${iw}`}><input type="range" min={0} max={1} step={0.05} value={iw} onChange={(e) => setIw(Number(e.target.value))} className="w-full accent-cyan" /></Field>
          {editable && <div className="flex justify-end gap-2">
            <Button loading={busy === "save"} onClick={() => save({})}>Reset to defaults</Button>
            <Button variant="primary" loading={busy === "save"} onClick={() => save({ bands, residual: { likelihood_reduction_weight: lw, impact_reduction_weight: iw } })}>Save configuration</Button>
          </div>}
        </fieldset>
      </Card>
    </div>
  );
}

type Metric = { mean: number; std: number };
function ModelReport() {
  const { data, error, isLoading } = useSWR<{ available: boolean; message?: string; data_provenance?: string; n_samples?: number; positive_rate?: number; cv_folds?: number; selected_model?: string; results?: Record<string, Record<string, Metric>>; feature_importance?: { feature: string; importance: number; method: string }[]; trained_at?: string; caveat?: string; generating_process?: { logit: string; label: string } }>("/risks/prioritization-model");
  if (error) return <ErrorState error={error} />;
  if (isLoading || !data) return <Loading rows={6} />;
  if (!data.available) return <EmptyState title="Model not trained">{data.message} Run <code>python scripts/train_and_evaluate.py</code>.</EmptyState>;
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-sev-medium/40 bg-sev-medium/10 p-3 text-sm text-[#ffe2a3]"><b>Experimental — synthetic data.</b> {data.caveat}</div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Cross-validated comparison" subtitle={`${data.n_samples} synthetic samples · ${data.cv_folds}-fold CV · positive rate ${Math.round((data.positive_rate ?? 0) * 100)}% · trained ${fmtDate(data.trained_at, true)}`} pad={false}>
          <div className="p-3"><Table head={["Model", "ROC AUC", "Avg precision", "F1@0.5", "Brier"]}>
            {Object.entries(data.results ?? {}).map(([m, r]) => (
              <tr key={m}><td>{label(m)}{m === data.selected_model && <Badge className="ml-1" color="#0aac23">Selected</Badge>}</td>
                {["roc_auc", "avg_precision", "f1@0.5", "brier"].map((k) => <td key={k} className="tabular-nums text-xs">{r[k] ? `${r[k].mean.toFixed(3)} ± ${r[k].std.toFixed(3)}` : "—"}</td>)}</tr>
            ))}
          </Table></div>
        </Card>
        <Card title="Permutation feature importance" subtitle="Drop in ROC AUC when the feature is shuffled">
          <ul className="space-y-1.5 text-sm">
            {data.feature_importance?.map((f) => {
              const max = Math.max(...(data.feature_importance ?? []).map((x) => x.importance), 0.0001);
              return <li key={f.feature} className="grid grid-cols-[180px_1fr_50px] items-center gap-2"><span className="truncate text-xs">{label(f.feature)}</span>
                <span className="h-2 rounded-full bg-cyan/70" style={{ width: `${(100 * f.importance) / max}%` }} /><span className="text-right text-xs tabular-nums">{f.importance.toFixed(3)}</span></li>;
            })}
          </ul>
        </Card>
      </div>
      {data.generating_process && <Card title="Synthetic generating process"><p className="font-mono text-xs text-text-2">{data.generating_process.logit}</p><p className="mt-1 font-mono text-xs text-text-3">{data.generating_process.label}</p></Card>}
      <Disclaimer>Production prioritisation uses the transparent rule-based L×I score. This model is shown for research transparency and is not used to rank live findings.</Disclaimer>
    </div>
  );
}
