"use client";

import { Activity, Cpu, Database, RefreshCw, Settings2, UserPlus, Users } from "lucide-react";
import { Fragment, useState } from "react";
import useSWR from "swr";
import { useSession } from "@/components/providers";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Input, Loading, Modal, PageHeader, Pager, Select, Table, Tabs } from "@/components/ui";
import { api, qs } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { fmtDate, label, relTime } from "@/lib/format";
import type { User } from "@/lib/types";

type Tab = "users" | "logs" | "models" | "system";

export default function AdminPage() {
  const { can } = useSession();
  const tabs = ([
    can("obligations:read") && { id: "users", label: "Users & roles" },
    can("logs:read") && { id: "logs", label: "Activity logs" },
    can("system:read") && { id: "models", label: "Model evaluations" },
    can("system:read") && { id: "system", label: "System status" },
  ].filter(Boolean)) as { id: Tab; label: string }[];
  const [tab, setTab] = useState<Tab>(tabs[0]?.id ?? "users");
  if (!tabs.length) return <EmptyState title="You do not have administrative permissions" />;
  return (
    <div>
      <PageHeader title="Administration" icon={<Settings2 className="h-5 w-5" />} subtitle="Users and roles, audit trail, model evaluation results and platform health" />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "users" && <UsersTab />}
      {tab === "logs" && <Logs />}
      {tab === "models" && <Models />}
      {tab === "system" && <System />}
    </div>
  );
}

function UsersTab() {
  const { can, me } = useSession();
  const { data, error, mutate } = useSWR<User[]>("/admin/users");
  const { data: roles } = useSWR<{ name: string; display_name: string; description: string; permissions: string[] }[]>(can("users:manage") ? "/admin/roles" : null);
  const { run, busy } = useAction();
  const [creating, setCreating] = useState(false);
  const manage = can("users:manage");
  const upd = async (u: User, body: Record<string, unknown>) => { await run(`u${u.id}`, () => api.patch(`/admin/users/${u.id}`, body), "User updated"); mutate(); };
  return (
    <div className="space-y-4">
      <Card pad={false} title={<span className="flex items-center gap-2"><Users className="h-4 w-4" />Users</span>} actions={manage && <Button size="sm" variant="primary" icon={<UserPlus className="h-3.5 w-3.5" />} onClick={() => setCreating(true)}>Add user</Button>}>
        <div className="p-3">{error ? <ErrorState error={error} /> : !data ? <Loading rows={5} /> : (
          <Table head={["Name", "Email", "Role", "Last login", "Status"]}>
            {data.map((u) => (
              <tr key={u.id}>
                <td>{u.full_name}<div className="text-xs text-text-3">{u.title}</div></td>
                <td className="text-xs">{u.email}</td>
                <td>{manage && u.id !== me?.user.id ? <Select aria-label={`Role for ${u.full_name}`} className="w-48 py-1 text-xs" value={u.role} onChange={(e) => upd(u, { role: e.target.value })} options={(roles ?? []).map((r) => ({ value: r.name, label: r.display_name }))} /> : <Badge>{u.role_display}</Badge>}</td>
                <td className="text-xs">{relTime(u.last_login_at)}</td>
                <td>{manage && u.id !== me?.user.id ? <Button size="sm" variant={u.is_active ? "ghost" : "secondary"} loading={busy === `u${u.id}`} onClick={() => upd(u, { is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Reactivate"}</Button> : <Badge color={u.is_active ? "#0aac23" : "#64748b"}>{u.is_active ? "Active" : "Inactive"}</Badge>}</td>
              </tr>
            ))}
          </Table>
        )}</div>
      </Card>
      {roles && (
        <Card title="Roles & permissions (RBAC)">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {roles.map((r) => <div key={r.name} className="rounded-lg border border-line p-3"><div className="font-medium">{r.display_name}</div><p className="text-xs text-text-3">{r.description}</p>
              <div className="mt-2 flex flex-wrap gap-1">{r.permissions.map((p) => <span key={p} className="rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[10px] text-text-2">{p}</span>)}</div></div>)}
          </div>
        </Card>
      )}
      {creating && <NewUser roles={roles ?? []} onClose={() => setCreating(false)} onSaved={() => mutate()} />}
    </div>
  );
}

function NewUser({ roles, onClose, onSaved }: { roles: { name: string; display_name: string }[]; onClose: () => void; onSaved: () => void }) {
  const { run, busy } = useAction();
  const [f, setF] = useState({ email: "", full_name: "", title: "", role: "viewer", password: "" });
  const submit = async () => { const r = await run("c", () => api.post("/admin/users", f), "User created"); if (r) { onSaved(); onClose(); } };
  return (
    <Modal open onClose={onClose} title="Add user" footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy === "c"} disabled={!f.email || f.full_name.length < 2 || f.password.length < 12} onClick={submit}>Create</Button></>}>
      <div className="space-y-3">
        <Field label="Full name"><Input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><Input type="email" autoComplete="off" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Role"><Select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} options={roles.map((r) => ({ value: r.name, label: r.display_name }))} /></Field>
        <Field label="Initial password" hint="At least 12 characters with upper- and lower-case letters and a digit"><Input type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}

function Logs() {
  const [f, setF] = useState({ action: "", outcome: "" });
  const [page, setPage] = useState(1);
  const { data: users } = useSWR<User[]>("/admin/users");
  const { data, error } = useSWR<Paged<{ id: number; user_id: number | null; action: string; entity_type: string | null; entity_id: string | null; details: Record<string, unknown> | null; ip_address: string | null; request_id: string | null; outcome: string; created_at: string }>>(`/admin/activity-logs${qs({ ...f, page, page_size: 40 })}`);
  const name = (id: number | null) => users?.find((u) => u.id === id)?.full_name ?? (id ? `#${id}` : "system");
  return (
    <Card pad={false} title={<span className="flex items-center gap-2"><Activity className="h-4 w-4" />Activity log</span>} subtitle="Append-only audit trail of user and system actions (no secrets or document contents are logged)">
      <div className="flex gap-2 border-b border-line p-3">
        <Input aria-label="Action prefix" placeholder="Action prefix, e.g. finding." value={f.action} onChange={(e) => { setF({ ...f, action: e.target.value }); setPage(1); }} className="max-w-xs" />
        <Select aria-label="Outcome" className="w-40" value={f.outcome} onChange={(e) => { setF({ ...f, outcome: e.target.value }); setPage(1); }} placeholder="Any outcome" options={["success", "failure"]} />
      </div>
      <div className="p-3">{error ? <ErrorState error={error} /> : !data ? <Loading rows={8} /> : (
        <>
          <Table head={["Time", "User", "Action", "Entity", "Details", "Outcome"]} empty={!data.items.length}>
            {data.items.map((l) => (
              <tr key={l.id}>
                <td className="whitespace-nowrap text-xs">{fmtDate(l.created_at, true)}</td>
                <td className="text-xs">{name(l.user_id)}</td>
                <td className="font-mono text-xs">{l.action}</td>
                <td className="text-xs">{l.entity_type ? `${l.entity_type} #${l.entity_id}` : "—"}</td>
                <td className="max-w-md truncate font-mono text-[10px] text-text-3" title={JSON.stringify(l.details)}>{l.details ? JSON.stringify(l.details) : ""}</td>
                <td><Badge color={l.outcome === "success" ? "#0aac23" : "#dc3c3d"}>{l.outcome}</Badge></td>
              </tr>
            ))}
          </Table>
          <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
        </>
      )}</div>
    </Card>
  );
}

function fmtMetric(v: unknown): string {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (v && typeof v === "object" && "mean" in (v as Record<string, unknown>)) return `${Number((v as { mean: number }).mean).toFixed(3)} ± ${Number((v as { std: number }).std).toFixed(3)}`;
  return typeof v === "string" || typeof v === "boolean" ? String(v) : "";
}

function Models() {
  const { data, error } = useSWR<{ id: number; model_name: string; model_version: string; task: string; metrics: Record<string, unknown>; dataset: string | null; data_provenance: string; notes: string | null; evaluated_at: string }[]>("/admin/model-evaluations");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading rows={6} />;
  if (!data.length) return <EmptyState title="No evaluations recorded">Run <code>python scripts/train_and_evaluate.py</code> to evaluate the models.</EmptyState>;
  return (
    <div className="space-y-4">
      {data.map((m) => (
        <Card key={m.id} title={<span className="flex flex-wrap items-center gap-2"><Cpu className="h-4 w-4" />{m.model_name} <span className="text-xs font-normal text-text-3">{m.model_version}</span></span>}
          subtitle={`${label(m.task)} · evaluated ${fmtDate(m.evaluated_at, true)} · dataset: ${m.dataset ?? "—"}`}
          actions={<Badge color={m.data_provenance === "synthetic" ? "#a78bfa" : "#0aac23"}>{label(m.data_provenance)} data</Badge>}>
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {Object.entries(m.metrics).filter(([, v]) => fmtMetric(v)).slice(0, 18).map(([k, v]) => <div key={k}><div className="text-[11px] uppercase tracking-wider text-text-3">{label(k)}</div><div className="tabular-nums">{fmtMetric(v)}</div></div>)}
          </div>
          {m.notes && <p className="mt-3 text-xs text-text-2">{m.notes}</p>}
        </Card>
      ))}
    </div>
  );
}

type SysStatus = {
  environment: string; database: { dialect: string; counts: Record<string, number> };
  llm_provider: { active: string; model: string; generative: boolean; configured: Record<string, boolean> };
  embeddings: Record<string, unknown>; reranker: Record<string, unknown> | null; index: { status: string; chunks: number; built_at: string | null; vector_backend: string | null; error: string | null };
  classifier_signals: Record<string, unknown>; scheduler: { running: boolean; enabled: boolean; last_tick: number | null; last_deadline_scan: number | null; last_feed_sync: number | null; errors: string[] };
  sources: { total: number; automated: number; failing: string[] }; n8n: { webhook_configured: boolean; service_token_configured: boolean; recent_deliveries: Record<string, unknown>[] };
};

function KV({ obj }: { obj: Record<string, unknown> | null | undefined }) {
  if (!obj) return <p className="text-xs text-text-3">Not available</p>;
  return <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">{Object.entries(obj).map(([k, v]) => <Fragment key={k}><dt className="text-text-3">{label(k)}</dt><dd className="break-words text-text-2">{typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}</dd></Fragment>)}</dl>;
}

function System() {
  const { can } = useSession();
  const { data: s, error, mutate } = useSWR<SysStatus>("/admin/system-status", { refreshInterval: 15000 });
  const { run, busy } = useAction();
  if (error) return <ErrorState error={error} />;
  if (!s) return <Loading rows={8} />;
  const ts = (v: number | null) => (v ? relTime(new Date(v * 1000).toISOString()) : "never");
  return (
    <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
      <Card title="LLM provider"><div className="space-y-2 text-sm">
        <p>Active: <b>{s.llm_provider.active}</b> {s.llm_provider.generative ? `(${s.llm_provider.model})` : "(extractive — no LLM calls)"}</p>
        <div className="flex flex-wrap gap-1">{Object.entries(s.llm_provider.configured).map(([k, v]) => <Badge key={k} color={v ? "#0aac23" : "#64748b"}>{k}: {v ? "configured" : "not configured"}</Badge>)}</div>
        <p className="text-xs text-text-3">API keys live only in server environment variables; the app works without any paid API.</p></div></Card>
      <Card title="Retrieval index" actions={can("users:manage") && <Button size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === "ri"} onClick={async () => { await run("ri", () => api.post("/admin/reindex"), "Re-index started"); mutate(); }}>Rebuild</Button>}>
        <KV obj={{ status: s.index.status, chunks: s.index.chunks, vector_backend: s.index.vector_backend, built: relTime(s.index.built_at), error: s.index.error ?? "none" }} /></Card>
      <Card title="Scheduler & monitoring"><KV obj={{ enabled: s.scheduler.enabled, running: s.scheduler.running, last_tick: ts(s.scheduler.last_tick), last_deadline_scan: ts(s.scheduler.last_deadline_scan), last_feed_sync: ts(s.scheduler.last_feed_sync), recent_errors: s.scheduler.errors.length }} /></Card>
      <Card title="Embeddings"><KV obj={s.embeddings} /></Card>
      <Card title="Reranker"><KV obj={s.reranker} /></Card>
      <Card title="Classifier signals"><KV obj={s.classifier_signals} /></Card>
      <Card title={<span className="flex items-center gap-2"><Database className="h-4 w-4" />Database ({s.database.dialect})</span>}><KV obj={s.database.counts} /></Card>
      <Card title="Regulatory sources"><KV obj={{ total: s.sources.total, automated: s.sources.automated, failing: s.sources.failing.join(", ") || "none" }} /></Card>
      <Card title="n8n integration"><div className="space-y-2">
        <KV obj={{ webhook_configured: s.n8n.webhook_configured, service_token_configured: s.n8n.service_token_configured, environment: s.environment }} />
        {s.n8n.recent_deliveries.length > 0 && <ul className="mt-2 space-y-0.5 font-mono text-[10px] text-text-3">{s.n8n.recent_deliveries.slice(-6).map((d, i) => <li key={i}>{JSON.stringify(d)}</li>)}</ul>}
      </div></Card>
    </div>
  );
}
