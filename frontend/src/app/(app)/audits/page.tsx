"use client";

import { FileSearch, Plus, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import { Can, useSession } from "@/components/providers";
import { Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, Loading, Meter, Modal, OriginBadge, PageHeader, Select, SeverityBadge, StatusBadge, Table, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { fmtDate, label } from "@/lib/format";
import type { Audit, Regulation, User } from "@/lib/types";

type AuditRow = Audit & { checklist_total: number; checklist_done: number; exceptions: number; findings: number };
type Insights = {
  missing_evidence: { checklist_item_id: number; audit_id: number; requirement: string; expected_evidence: string | null; status: string; basis: string }[];
  recurring_weaknesses: { element: string; label: string; topic: string | null; occurrences: number; assessments: number; recommended_action: string; basis: string }[];
  corrective_actions: { finding_id: number; risk_level: string; status: string; reference: string; missing: string[]; action: string; basis: string }[];
  basis_legend: Record<string, string>;
};
type Summary = { mode: string; provider: string; model?: string; headline: string; summary_paragraphs: string[]; priorities: string[]; llm_error?: string };

export default function AuditsPage() {
  const { data, error, isLoading, mutate } = useSWR<AuditRow[]>("/audits");
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-4">
      <PageHeader title="Audit Center" icon={<FileSearch className="h-5 w-5" />} subtitle="Audit planning, checklists, evidence and the evidence-backed Audit & Risk Assistant"
        actions={<Can perm="audits:manage"><Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setOpen(true)}>New audit</Button></Can>} />
      <Card pad={false} title="Audits"><div className="p-3">
        {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={4} /> : !data.length ? <EmptyState title="No audits planned" /> : (
          <Table head={["Audit", "Type", "Period", "Status", "Checklist progress", "Findings"]}>
            {data.map((a) => (
              <tr key={a.id}>
                <td><Link href={`/audits/${a.id}`} className="font-medium hover:text-cyan">{a.title}</Link><div className="flex items-center gap-1 font-mono text-[11px] text-text-3">{a.code} <OriginBadge origin={a.data_origin} /></div></td>
                <td className="text-xs">{label(a.audit_type)}</td>
                <td className="whitespace-nowrap text-xs">{fmtDate(a.planned_start)} – {fmtDate(a.planned_end)}</td>
                <td><Badge>{label(a.status)}</Badge></td>
                <td className="w-48"><div className="mb-1 text-xs">{a.checklist_done}/{a.checklist_total} tested · {a.exceptions} exception(s)</div><Meter value={a.checklist_total ? (100 * a.checklist_done) / a.checklist_total : 0} /></td>
                <td className="tabular-nums">{a.findings}</td>
              </tr>
            ))}
          </Table>
        )}
      </div></Card>
      <Assistant />
      <NewAudit open={open} onClose={() => setOpen(false)} />
    </div>
  );
}

function Assistant() {
  const { can } = useSession();
  const { data, error } = useSWR<Insights>("/audit-assistant/insights");
  const [summary, setSummary] = useState<Summary | null>(null);
  const { run, busy } = useAction();
  const basis = (b: string) => <Badge color={b.startsWith("finding") ? "#0aac23" : b.startsWith("checklist") ? "#22d3ee" : "#94a3b8"} title={b.split(" + ").map((x) => data?.basis_legend[x] ?? x).join(" + ")}>{b}</Badge>;
  return (
    <Card title={<span className="flex items-center gap-2"><Sparkles className="h-4 w-4 text-violet" />AI Audit & Risk Assistant</span>}
      subtitle="Every insight is derived from recorded findings, checklist state or the control taxonomy — the basis is labelled on each item"
      actions={can("copilot:use") && <Button variant="ai" size="sm" loading={busy === "s"} onClick={async () => { const r = await run("s", () => api.post<Summary>("/audit-assistant/summary")); if (r) setSummary(r); }}>Generate management summary</Button>}>
      {error ? <ErrorState error={error} /> : !data ? <Loading rows={4} /> : (
        <div className="space-y-5">
          {summary && (
            <div className="rounded-lg border border-violet/30 bg-violet/5 p-3 text-sm">
              <div className="mb-1 font-semibold">{summary.headline}</div>
              {summary.summary_paragraphs.map((p, i) => <p key={i} className="mb-1.5 text-text-2">{p}</p>)}
              <ul className="list-disc pl-5 text-text-2">{summary.priorities.map((p, i) => <li key={i}>{p}</li>)}</ul>
              <p className="mt-2 text-[11px] text-text-3">Mode: {summary.mode} ({summary.provider}{summary.model ? ` ${summary.model}` : ""}) — generated only from the aggregated facts of this organisation.{summary.llm_error ? ` LLM failed (${summary.llm_error}); template used.` : ""}</p>
            </div>
          )}
          <div className="grid gap-4 lg:grid-cols-2">
            <section>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-3">Recurring control weaknesses</h3>
              {!data.recurring_weaknesses.length ? <p className="text-sm text-text-3">No element is missing in more than one finding.</p> : (
                <ul className="space-y-2 text-sm">{data.recurring_weaknesses.map((w) => (
                  <li key={w.element} className="rounded-lg border border-line p-2.5"><div className="flex flex-wrap items-center gap-2"><b>{w.label}</b><span className="text-xs text-text-3">{w.topic} · missing in {w.occurrences} findings across {w.assessments} assessment(s)</span>{basis(w.basis)}</div>
                    <p className="mt-1 text-xs text-text-2">{w.recommended_action}</p></li>
                ))}</ul>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-3">Prioritised corrective actions</h3>
              <ul className="scroll-thin max-h-96 space-y-2 overflow-y-auto text-sm">{data.corrective_actions.map((c) => (
                <li key={c.finding_id} className="rounded-lg border border-line p-2.5"><div className="flex flex-wrap items-center gap-2"><SeverityBadge level={c.risk_level} /><StatusBadge status={c.status} /><span className="font-mono text-xs text-cyan">{c.reference}</span>{basis(c.basis)}</div>
                  <p className="mt-1 text-xs text-text-2">{c.action}</p></li>
              ))}{!data.corrective_actions.length && <li className="text-text-3">No open gaps.</li>}</ul>
            </section>
          </div>
          <section>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-3">Checklist items missing evidence ({data.missing_evidence.length})</h3>
            <ul className="space-y-1 text-sm">{data.missing_evidence.slice(0, 10).map((m) => (
              <li key={m.checklist_item_id} className="flex flex-wrap items-center gap-2"><Link href={`/audits/${m.audit_id}`} className="hover:text-cyan">{m.requirement}</Link><Badge>{label(m.status)}</Badge>{basis(m.basis)}</li>
            ))}</ul>
          </section>
          <Disclaimer />
        </div>
      )}
    </Card>
  );
}

function NewAudit({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { data: regs } = useSWR<Paged<Regulation>>(open ? "/regulations?page_size=200" : null);
  const { data: users } = useSWR<User[]>(open ? "/admin/users" : null);
  const { run, busy } = useAction();
  const [f, setF] = useState({ title: "", audit_type: "internal", scope: "", lead_auditor_id: "", planned_start: "", planned_end: "" });
  const [sel, setSel] = useState<number[]>([]);
  const submit = async () => {
    const a = await run("c", () => api.post<Audit & { checklist_items_generated: number }>("/audits", {
      ...f, lead_auditor_id: f.lead_auditor_id ? Number(f.lead_auditor_id) : null, planned_start: f.planned_start || null, planned_end: f.planned_end || null, regulation_ids: sel, generate_checklist: true,
    }));
    if (a) { onClose(); router.push(`/audits/${a.id}`); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Plan a new audit" wide footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={f.title.length < 3} loading={busy === "c"} onClick={submit}>Create & generate checklist</Button></>}>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="md:col-span-2"><Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field></div>
        <Field label="Type"><Select value={f.audit_type} onChange={(e) => setF({ ...f, audit_type: e.target.value })} options={["internal", "regulatory_readiness", "thematic"].map((v) => ({ value: v, label: label(v) }))} /></Field>
        <Field label="Lead auditor"><Select value={f.lead_auditor_id} onChange={(e) => setF({ ...f, lead_auditor_id: e.target.value })} placeholder="Me" options={(users ?? []).map((u) => ({ value: u.id, label: `${u.full_name} (${u.role_display})` }))} /></Field>
        <Field label="Planned start"><Input type="date" value={f.planned_start} onChange={(e) => setF({ ...f, planned_start: e.target.value })} /></Field>
        <Field label="Planned end"><Input type="date" value={f.planned_end} onChange={(e) => setF({ ...f, planned_end: e.target.value })} /></Field>
        <div className="md:col-span-2"><Field label="Scope"><Textarea rows={2} value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })} /></Field></div>
        <div className="md:col-span-2"><Field label={`Regulations in scope (${sel.length}) — checklist items are generated from their extracted obligations`}>
          <ul className="scroll-thin max-h-56 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
            {(regs?.items ?? []).map((r) => <li key={r.id}><label className="flex gap-2 text-sm"><input type="checkbox" className="accent-cyan" checked={sel.includes(r.id)} onChange={() => setSel(sel.includes(r.id) ? sel.filter((x) => x !== r.id) : [...sel, r.id])} /><span className="font-mono text-xs text-cyan">{r.citation}</span>{r.title}</label></li>)}
          </ul></Field></div>
      </div>
    </Modal>
  );
}
