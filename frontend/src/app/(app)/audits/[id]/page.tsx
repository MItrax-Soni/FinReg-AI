"use client";

import { EvidenceTable } from "@/components/evidence";
import { ArrowLeft, FileDown, Plus, RefreshCw, Upload } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import useSWR from "swr";
import { useSession } from "@/components/providers";
import { Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, OriginBadge, PageHeader, Select, SeverityBadge, Table, Tabs, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate, label } from "@/lib/format";
import type { Audit, AuditFinding, ChecklistItem, Evidence, Regulation, User } from "@/lib/types";

type Detail = Audit & { regulations: Regulation[]; checklist: ChecklistItem[]; findings: AuditFinding[]; evidence: Evidence[] };
type Tab = "checklist" | "findings" | "evidence";
const ITEM_COLOR: Record<string, string> = { not_started: "#94a3b8", evidence_requested: "#fbb315", satisfactory: "#0aac23", exception: "#dc3c3d" };

export default function AuditDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: a, error, mutate } = useSWR<Detail>(`/audits/${id}`);
  const { can } = useSession();
  const { run, busy } = useAction();
  const [tab, setTab] = useState<Tab>("checklist");
  const [item, setItem] = useState<ChecklistItem | null>(null);
  const [newFinding, setNewFinding] = useState(false);
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (!a) return <Loading rows={8} />;
  const manage = can("audits:manage");
  const report = async (format: string) => {
    const r = await run("rep", () => api.post<{ id: number }>("/reports", { report_type: "audit_findings", format, audit_id: a.id }), "Audit findings report generated");
    if (r) window.open(api.href(`/reports/${r.id}/download`), "_blank");
  };
  return (
    <div>
      <Link href="/audits" className="mb-3 inline-flex items-center gap-1 text-xs text-text-3 hover:text-text"><ArrowLeft className="h-3.5 w-3.5" /> Audit Center</Link>
      <PageHeader title={a.title} subtitle={<span className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs">{a.code}</span><Badge>{label(a.audit_type)}</Badge><OriginBadge origin={a.data_origin} /><span className="text-text-3">{fmtDate(a.planned_start)} – {fmtDate(a.planned_end)}</span></span>}
        actions={<>
          {manage && <Select aria-label="Audit status" className="w-40" value={a.status} onChange={async (e) => { await run("st", () => api.patch(`/audits/${a.id}`, { status: e.target.value }), "Audit status updated"); mutate(); }} options={["planned", "fieldwork", "reporting", "closed"].map((v) => ({ value: v, label: label(v) }))} />}
          {can("reports:generate") && <Button icon={<FileDown className="h-4 w-4" />} loading={busy === "rep"} onClick={() => report("pdf")}>Findings report</Button>}
        </>} />
      {a.scope && <p className="mb-3 max-w-4xl text-sm text-text-2">{a.scope}</p>}
      <p className="mb-4 flex flex-wrap gap-1 text-xs">{a.regulations.map((r) => <Link key={r.id} href={`/regulatory/${r.id}`}><Badge>{r.citation}</Badge></Link>)}</p>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ id: "checklist", label: "Checklist", count: a.checklist.length }, { id: "findings", label: "Audit findings", count: a.findings.length }, { id: "evidence", label: "Evidence", count: a.evidence.length }]} />
      {tab === "checklist" && (
        <Card pad={false} title="Audit checklist" subtitle="Generated from extracted obligations; an item can only be marked satisfactory with evidence or notes"
          actions={manage && <Button size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === "gen"} onClick={async () => { const r = await run("gen", () => api.post<{ added: number }>(`/audits/${a.id}/checklist/generate`)); if (r) { mutate(); } }}>Add items from new obligations</Button>}>
          <div className="p-3"><Table head={["#", "Requirement", "Expected evidence", "Status", "Evidence", ""]} empty={!a.checklist.length}>
            {a.checklist.map((i) => (
              <tr key={i.id}>
                <td className="text-xs text-text-3">{i.order_index + 1}</td>
                <td className="max-w-lg text-sm">{i.requirement}<div className="text-[11px] text-text-3">{i.basis}</div></td>
                <td className="max-w-xs text-xs text-text-2">{i.expected_evidence}</td>
                <td><Badge color={ITEM_COLOR[i.status]}>{label(i.status)}</Badge></td>
                <td className="text-xs">{(i.evidence_ids ?? []).length}</td>
                <td><Button size="sm" variant="ghost" onClick={() => setItem(i)}>{manage ? "Test" : "View"}</Button></td>
              </tr>
            ))}
          </Table></div>
        </Card>
      )}
      {tab === "findings" && (
        <Card pad={false} title="Audit findings" actions={manage && <Button size="sm" variant="primary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setNewFinding(true)}>Record finding</Button>}>
          <div className="p-3"><Table head={["Finding", "Severity", "Root cause", "Corrective action", "Due", "Status"]} empty={!a.findings.length}>
            {a.findings.map((f) => (
              <tr key={f.id}>
                <td className="max-w-sm"><div className="font-medium">{f.title}</div><div className="text-xs text-text-2">{f.description}</div></td>
                <td><SeverityBadge level={f.severity} /></td>
                <td className="max-w-xs text-xs">{f.root_cause}</td>
                <td className="max-w-xs text-xs">{f.corrective_action}</td>
                <td className="text-xs">{fmtDate(f.due_date)}</td>
                <td>{manage ? <Select aria-label="Finding status" className="w-32 py-1 text-xs" value={f.status} onChange={async (e) => { await run("fs", () => api.patch(`/audit-findings/${f.id}`, { status: e.target.value }), "Finding updated"); mutate(); }} options={["open", "in_progress", "closed"]} /> : <Badge>{label(f.status)}</Badge>}</td>
              </tr>
            ))}
          </Table></div>
        </Card>
      )}
      {tab === "evidence" && <EvidenceTable evidence={a.evidence} onChange={() => mutate()} />}
      {item && <ItemModal item={item} auditId={a.id} onClose={() => setItem(null)} onSaved={() => mutate()} />}
      <FindingForm open={newFinding} auditId={a.id} onClose={() => setNewFinding(false)} onSaved={() => mutate()} />
    </div>
  );
}

function ItemModal({ item, auditId, onClose, onSaved }: { item: ChecklistItem; auditId: number; onClose: () => void; onSaved: () => void }) {
  const { can } = useSession();
  const { run, busy } = useAction();
  const [status, setStatus] = useState(item.status);
  const [notes, setNotes] = useState(item.notes ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [desc, setDesc] = useState("");
  const { data: ev, mutate } = useSWR<Evidence[]>(`/evidence?linked_type=checklist_item&linked_id=${item.id}`);
  const upload = async () => {
    if (!file) return;
    const fd = new FormData(); fd.append("file", file); fd.append("description", desc); fd.append("linked_type", "checklist_item"); fd.append("linked_id", String(item.id));
    const r = await run("up", () => api.upload("/evidence", fd), "Evidence uploaded and linked");
    if (r) { setFile(null); setDesc(""); mutate(); onSaved(); }
  };
  const save = async () => {
    const r = await run("s", () => api.patch(`/checklist-items/${item.id}`, { status, notes }), "Checklist item updated");
    if (r) { onSaved(); onClose(); }
  };
  const manage = can("audits:manage");
  return (
    <Modal open onClose={onClose} title={`Checklist item — audit #${auditId}`} wide footer={manage ? <><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy === "s"} onClick={save}>Save</Button></> : undefined}>
      <div className="space-y-3 text-sm">
        <p className="leading-relaxed">{item.requirement}</p>
        <p className="text-xs text-text-3">Expected evidence: {item.expected_evidence ?? "—"} · Basis: {item.basis}</p>
        <div>
          <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Linked evidence</h4>
          {!ev ? <Loading rows={1} /> : !ev.length ? <p className="text-xs text-text-3">None yet.</p> : (
            <ul className="space-y-1 text-xs">{ev.map((e) => <li key={e.id}><a className="text-cyan hover:underline" href={api.href(`/evidence/${e.id}/download`)}>{e.filename}</a> {e.verified ? <Badge color="#0aac23">Verified</Badge> : <Badge color="#fbb315">Unverified</Badge>}</li>)}</ul>
          )}
        </div>
        {can("evidence:upload") && (
          <div className="flex flex-wrap items-end gap-2 rounded-lg border border-line p-2">
            <Field label="Upload evidence"><Input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
            <Field label="Description"><Input value={desc} onChange={(e) => setDesc(e.target.value)} /></Field>
            <Button icon={<Upload className="h-4 w-4" />} disabled={!file} loading={busy === "up"} onClick={upload}>Upload</Button>
          </div>
        )}
        {manage && <div className="grid gap-3 md:grid-cols-3">
          <Field label="Test result"><Select value={status} onChange={(e) => setStatus(e.target.value)} options={Object.keys(ITEM_COLOR).map((v) => ({ value: v, label: label(v) }))} /></Field>
          <div className="md:col-span-2"><Field label="Testing notes"><Textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field></div>
        </div>}
      </div>
    </Modal>
  );
}

function FindingForm({ open, auditId, onClose, onSaved }: { open: boolean; auditId: number; onClose: () => void; onSaved: () => void }) {
  const { data: users } = useSWR<User[]>(open ? "/admin/users" : null);
  const { run, busy } = useAction();
  const blank = { title: "", description: "", severity: "Moderate", root_cause: "", control_area: "", corrective_action: "", owner_id: "", due_date: "" };
  const [f, setF] = useState(blank);
  const submit = async () => {
    const r = await run("c", () => api.post(`/audits/${auditId}/findings`, { ...f, owner_id: f.owner_id ? Number(f.owner_id) : null, due_date: f.due_date || null }), "Audit finding recorded");
    if (r) { setF(blank); onSaved(); onClose(); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Record audit finding" wide footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={f.title.length < 3 || f.description.length < 3} loading={busy === "c"} onClick={submit}>Save</Button></>}>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="md:col-span-2"><Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field></div>
        <div className="md:col-span-2"><Field label="Condition / description"><Textarea rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field></div>
        <Field label="Severity"><Select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })} options={["Low", "Moderate", "High", "Critical"]} /></Field>
        <Field label="Control area"><Input value={f.control_area} onChange={(e) => setF({ ...f, control_area: e.target.value })} /></Field>
        <div className="md:col-span-2"><Field label="Root cause"><Textarea rows={2} value={f.root_cause} onChange={(e) => setF({ ...f, root_cause: e.target.value })} /></Field></div>
        <div className="md:col-span-2"><Field label="Corrective action"><Textarea rows={2} value={f.corrective_action} onChange={(e) => setF({ ...f, corrective_action: e.target.value })} /></Field></div>
        <Field label="Owner"><Select value={f.owner_id} onChange={(e) => setF({ ...f, owner_id: e.target.value })} placeholder="—" options={(users ?? []).map((u) => ({ value: u.id, label: u.full_name }))} /></Field>
        <Field label="Due date"><Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}
