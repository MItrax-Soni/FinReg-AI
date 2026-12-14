"use client";

import { BellRing, ListChecks, Plus, ScanSearch } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import useSWR from "swr";
import { CategoryBars } from "@/components/charts";
import { Can, useJurisdiction, useSession } from "@/components/providers";
import {
  Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, JurisdictionBadge, Loading, Modal, OriginBadge, PageHeader, Pager,
  Select, Stat, StatusBadge, Table, Tabs, Textarea,
} from "@/components/ui";
import { api, qs } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { daysUntil, fmtDate, label, relTime, SEV_COLOR, STATUS_COLOR } from "@/lib/format";
import type { Evidence, Obligation, RegisterEntry, Task, User } from "@/lib/types";

type Tab = "register" | "remediation" | "library";
const REGISTER_STATUSES = ["Not Assessed", "Compliant", "Partially Compliant", "Non-Compliant", "Insufficient Evidence", "In Remediation", "Not Applicable"];
const TASK_STATUSES = ["open", "in_progress", "pending_verification", "completed", "cancelled"];
const PRIORITY_COLOR: Record<string, string> = { Critical: SEV_COLOR.Critical, High: SEV_COLOR.High, Medium: SEV_COLOR.Medium, Low: SEV_COLOR.Low };

export default function ObligationsPage() {
  return <Suspense fallback={<Loading rows={8} />}><Inner /></Suspense>;
}

function Inner() {
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as Tab) || "register";
  const { data: sum, mutate: mutSum } = useSWR<{ total: number; by_status: Record<string, number>; overdue: number; due_14d: number; unassigned: number; escalated: number; evidence_missing: number; scheduler: { running: boolean; enabled: boolean; last_deadline_scan: number | null } }>("/register/summary");
  const { run, busy } = useAction();
  const scan = async () => {
    const r = await run("scan", () => api.post<Record<string, number>>("/monitoring/scan"));
    if (r) { mutSum(); alertScan(r); }
  };
  const [scanResult, setScanResult] = useState<Record<string, number> | null>(null);
  const alertScan = (r: Record<string, number>) => setScanResult(r);
  return (
    <div>
      <PageHeader title="Obligations & Monitoring" icon={<ListChecks className="h-5 w-5" />}
        subtitle={<>Obligation register, owners, deadlines and remediation · deadline scan last ran {sum?.scheduler.last_deadline_scan ? relTime(new Date(sum.scheduler.last_deadline_scan * 1000).toISOString()) : "never (this process)"}{sum && !sum.scheduler.enabled ? " · scheduler disabled" : ""}</>}
        actions={<Can perm="obligations:manage"><Button icon={<ScanSearch className="h-4 w-4" />} loading={busy === "scan"} onClick={scan}>Run deadline & escalation scan</Button></Can>} />
      {scanResult && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-cyan/30 bg-cyan/5 px-3 py-2 text-sm" role="status">
          <BellRing className="h-4 w-4 text-cyan" /> Scan complete: {scanResult.upcoming} upcoming · {scanResult.overdue} overdue · {scanResult.escalated} escalated · {scanResult.tasks_overdue} overdue tasks · {scanResult.notifications} notification(s) sent. Nothing is auto-resolved.
          <button className="ml-auto text-xs text-text-3 hover:text-text" onClick={() => setScanResult(null)}>Dismiss</button>
        </div>
      )}
      {sum && (
        <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <Stat label="Register entries" value={sum.total} />
          <Stat label="Overdue" value={sum.overdue} accent={SEV_COLOR.Critical} />
          <Stat label="Due in 14 days" value={sum.due_14d} accent={SEV_COLOR.Medium} />
          <Stat label="Escalated" value={sum.escalated} accent={SEV_COLOR.High} />
          <Stat label="Unassigned" value={sum.unassigned} accent="#94a3b8" />
          <Stat label="Evidence missing" value={sum.evidence_missing} accent="#a78bfa" />
        </div>
      )}
      <Tabs<Tab> value={tab} onChange={(t) => router.replace(`/obligations?tab=${t}`)} tabs={[
        { id: "register", label: "Obligation register", count: sum?.total }, { id: "remediation", label: "Remediation tasks" }, { id: "library", label: "Obligation library" },
      ]} />
      {tab === "register" && <Register focus={sp.get("entry")} byStatus={sum?.by_status} onChange={() => mutSum()} />}
      {tab === "remediation" && <Remediation focus={sp.get("task")} />}
      {tab === "library" && <Library onAdded={() => mutSum()} />}
    </div>
  );
}

function useUsers() {
  const { can } = useSession();
  return useSWR<User[]>(can("obligations:read") ? "/admin/users" : null).data ?? [];
}

// ---------------------------------------------------------------- register
function Register({ focus, byStatus, onChange }: { focus: string | null; byStatus?: Record<string, number>; onChange: () => void }) {
  const { jurisdiction } = useJurisdiction();
  const users = useUsers();
  const [f, setF] = useState({ q: "", status: "", owner_id: "", overdue: false, due_within_days: "" });
  const [qIn, setQIn] = useState("");
  const [page, setPage] = useState(1);
  const [edit, setEdit] = useState<RegisterEntry | null>(null);
  useEffect(() => { const t = setTimeout(() => { setF((x) => ({ ...x, q: qIn })); setPage(1); }, 350); return () => clearTimeout(t); }, [qIn]);
  const { data, error, isLoading, mutate } = useSWR<Paged<RegisterEntry>>(`/register${qs({ ...f, jurisdiction: jurisdiction === "ALL" ? "" : jurisdiction, page, page_size: 25 })}`);
  const [focusDismissed, setFocusDismissed] = useState(false);
  const shown = edit ?? (!focusDismissed && focus && data ? data.items.find((x) => String(x.id) === focus) ?? null : null);
  const set = (k: keyof typeof f, v: string | boolean) => { setF((x) => ({ ...x, [k]: v })); setPage(1); };
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
      <Card pad={false}>
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <Input aria-label="Search register" placeholder="Search obligation text or citation…" value={qIn} onChange={(e) => setQIn(e.target.value)} className="max-w-xs" />
          <Select aria-label="Status" className="w-48" value={f.status} onChange={(e) => set("status", e.target.value)} placeholder="Any status" options={[...REGISTER_STATUSES, "Partially Compliant (pending review)", "Non-Compliant (pending review)", "Compliant (pending review)", "Insufficient Evidence (pending review)"]} />
          <Select aria-label="Owner" className="w-44" value={f.owner_id} onChange={(e) => set("owner_id", e.target.value)} placeholder="Any owner" options={users.map((u) => ({ value: u.id, label: u.full_name }))} />
          <Select aria-label="Due window" className="w-36" value={f.due_within_days} onChange={(e) => set("due_within_days", e.target.value)} placeholder="Any due date" options={[{ value: "7", label: "Due ≤ 7 days" }, { value: "30", label: "Due ≤ 30 days" }]} />
          <label className="flex items-center gap-1.5 text-sm text-text-2"><input type="checkbox" className="accent-cyan" checked={f.overdue} onChange={(e) => set("overdue", e.target.checked)} />Overdue only</label>
        </div>
        <div className="p-3">
          {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={8} /> : (
            <>
              <Table head={["Obligation", "Owner / unit", "Due", "Status", "Evidence", ""]} empty={!data.items.length}>
                {data.items.map((e) => {
                  const d = daysUntil(e.due_date);
                  const overdue = d !== null && d < 0 && e.status !== "Compliant";
                  return (
                    <tr key={e.id}>
                      <td className="max-w-lg"><div className="flex items-center gap-1.5 text-xs"><JurisdictionBadge j={e.jurisdiction} /><span className="font-mono text-cyan">{e.citation} {e.clause_ref}</span>{!e.obligation_active && <Badge color="#f18a59">Source superseded</Badge>}</div>
                        <div className="mt-0.5 line-clamp-2 text-sm">{e.description}</div></td>
                      <td className="text-xs">{e.owner ?? <span className="text-sev-medium">Unassigned</span>}<div className="text-text-3">{e.business_unit}</div></td>
                      <td className="whitespace-nowrap text-xs">{fmtDate(e.due_date)}
                        {d !== null && <div className={overdue ? "text-[#ff9c9c]" : "text-text-3"}>{overdue ? `${-d} d overdue` : d >= 0 ? `in ${d} d` : ""}</div>}
                        {e.escalation_level > 0 && <Badge color={SEV_COLOR.High}>Escalation L{e.escalation_level}</Badge>}</td>
                      <td><StatusBadge status={e.status} /></td>
                      <td className="text-xs">{label(e.evidence_status)}</td>
                      <td><Button size="sm" variant="ghost" onClick={() => setEdit(e)}>Manage</Button></td>
                    </tr>
                  );
                })}
              </Table>
              <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
            </>
          )}
        </div>
      </Card>
      <Card title="Register by status">
        {byStatus ? <CategoryBars height={260} colors={{ ...STATUS_COLOR, "In Remediation": "#22d3ee", "Not Applicable": "#64748b" }}
          data={Object.entries(byStatus).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ name: k.replace(" (pending review)", "*"), value: v }))} /> : <Loading />}
        <p className="mt-2 text-[11px] text-text-3">* pending human review of the assessment finding</p>
      </Card>
      <EntryModal key={shown?.id ?? "none"} entry={shown} users={users} onClose={() => { setEdit(null); setFocusDismissed(true); }} onSaved={() => { mutate(); onChange(); }} />
    </div>
  );
}

function EntryModal({ entry, users, onClose, onSaved }: { entry: RegisterEntry | null; users: User[]; onClose: () => void; onSaved: () => void }) {
  const { can } = useSession();
  const { run, busy } = useAction();
  // Parent remounts this component per entry (key), so state is initialised from props once.
  const [form, setForm] = useState(() => entry
    ? { owner_id: entry.owner_id ? String(entry.owner_id) : "", business_unit: entry.business_unit ?? "", due_date: entry.due_date ?? "",
        frequency: entry.frequency ?? "", status: entry.status, evidence_status: entry.evidence_status, notes: entry.notes ?? "" }
    : { owner_id: "", business_unit: "", due_date: "", frequency: "", status: "", evidence_status: "", notes: "" });
  if (!entry) return null;
  const editable = can("obligations:manage");
  const save = async (mark_reviewed = false) => {
    const body: Record<string, unknown> = { business_unit: form.business_unit, frequency: form.frequency || null, evidence_status: form.evidence_status, notes: form.notes, mark_reviewed };
    if (form.owner_id) body.owner_id = Number(form.owner_id);
    if (form.due_date) body.due_date = form.due_date;
    if (form.status !== entry.status) body.status = form.status;
    const r = await run("save", () => api.patch(`/register/${entry.id}`, body), mark_reviewed ? "Marked as reviewed" : "Register entry updated");
    if (r) { onSaved(); onClose(); }
  };
  const statusOptions = [...new Set([entry.status, ...REGISTER_STATUSES])].filter((s) => s !== "Compliant" || can("findings:review") || entry.status === "Compliant");
  return (
    <Modal open onClose={onClose} title={`${entry.citation} ${entry.clause_ref}`} wide
      footer={editable ? <><Button variant="ghost" onClick={onClose}>Cancel</Button><Button loading={busy === "save"} onClick={() => save(true)}>Save & mark reviewed</Button><Button variant="primary" loading={busy === "save"} onClick={() => save()}>Save</Button></> : undefined}>
      <p className="mb-2 text-sm leading-relaxed">{entry.description}</p>
      <p className="mb-4 flex flex-wrap items-center gap-2 text-xs text-text-3">{entry.regulation_title} · {entry.authority} <OriginBadge origin={entry.data_origin} />
        · last reviewed {fmtDate(entry.last_reviewed_at)} · next review {fmtDate(entry.next_review_at)}</p>
      <fieldset disabled={!editable} className="grid gap-3 md:grid-cols-2">
        <Field label="Owner"><Select value={form.owner_id} onChange={(e) => setForm({ ...form, owner_id: e.target.value })} placeholder="Unassigned" options={users.filter((u) => u.is_active).map((u) => ({ value: u.id, label: `${u.full_name} (${u.role_display})` }))} /></Field>
        <Field label="Business unit"><Input value={form.business_unit} onChange={(e) => setForm({ ...form, business_unit: e.target.value })} /></Field>
        <Field label="Due date"><Input type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} /></Field>
        <Field label="Review frequency"><Select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })} placeholder="—" options={["daily", "weekly", "monthly", "quarterly", "semi-annual", "annual", "periodic", "event-driven"]} /></Field>
        <Field label="Status" hint={can("findings:review") ? undefined : "Marking Compliant requires reviewer authority"}><Select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} options={statusOptions} /></Field>
        <Field label="Evidence status"><Select value={form.evidence_status} onChange={(e) => setForm({ ...form, evidence_status: e.target.value })} options={["missing", "partial", "documented", "provided", "verified"].map((v) => ({ value: v, label: label(v) }))} /></Field>
        <div className="md:col-span-2"><Field label="Notes"><Textarea rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field></div>
      </fieldset>
    </Modal>
  );
}

// ---------------------------------------------------------------- remediation
function Remediation({ focus }: { focus: string | null }) {
  const { me, can } = useSession();
  const users = useUsers();
  const [status, setStatus] = useState("open,in_progress,pending_verification");
  const [mine, setMine] = useState(false);
  const [overdue, setOverdue] = useState(false);
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<Task | null>(null);
  const [creating, setCreating] = useState(false);
  const { data, error, isLoading, mutate } = useSWR<Paged<Task>>(`/tasks${qs({ status, mine, overdue, page, page_size: 25 })}`);
  const [focusDismissed, setFocusDismissed] = useState(false);
  const shown = sel ?? (!focusDismissed && focus && data ? data.items.find((x) => String(x.id) === focus) ?? null : null);
  return (
    <Card pad={false} title="Remediation tasks" subtitle="Completion requires a different person to verify (four-eyes) with evidence or notes"
      actions={can("remediation:manage") && <Button size="sm" variant="primary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setCreating(true)}>New task</Button>}>
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
        <Select aria-label="Status" className="w-64" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}
          options={[{ value: "open,in_progress,pending_verification", label: "Active (open / in progress / verifying)" }, { value: "", label: "All statuses" }, ...TASK_STATUSES.map((s) => ({ value: s, label: label(s) }))]} />
        <label className="flex items-center gap-1.5 text-sm text-text-2"><input type="checkbox" className="accent-cyan" checked={mine} onChange={(e) => { setMine(e.target.checked); setPage(1); }} />Assigned to me</label>
        <label className="flex items-center gap-1.5 text-sm text-text-2"><input type="checkbox" className="accent-cyan" checked={overdue} onChange={(e) => { setOverdue(e.target.checked); setPage(1); }} />Overdue</label>
      </div>
      <div className="p-3">
        {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={6} /> : (
          <>
            <Table head={["Task", "Assignee", "Priority", "Due", "Status", ""]} empty={!data.items.length}>
              {data.items.map((t) => {
                const d = daysUntil(t.due_date);
                const od = d !== null && d < 0 && !["completed", "cancelled"].includes(t.status);
                return (
                  <tr key={t.id}>
                    <td className="max-w-lg"><div className="text-sm">{t.title}</div><div className="text-[11px] text-text-3">{label(t.source_type)} #{t.source_id} · <OriginBadge origin={t.data_origin} /></div></td>
                    <td className="text-xs">{t.assignee ?? "—"}{t.assignee_id === me?.user.id && <Badge className="ml-1">You</Badge>}</td>
                    <td><Badge color={PRIORITY_COLOR[t.priority]}>{t.priority}</Badge></td>
                    <td className="whitespace-nowrap text-xs">{fmtDate(t.due_date)}{od && <div className="text-[#ff9c9c]">{-d!} d overdue</div>}{t.escalation_level > 0 && <div><Badge color={SEV_COLOR.High}>Escalated L{t.escalation_level}</Badge></div>}</td>
                    <td><Badge color={t.status === "completed" ? "#0aac23" : t.status === "pending_verification" ? "#a78bfa" : t.status === "cancelled" ? "#64748b" : "#22d3ee"}>{label(t.status)}</Badge></td>
                    <td><Button size="sm" variant="ghost" onClick={() => setSel(t)}>Open</Button></td>
                  </tr>
                );
              })}
            </Table>
            <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      <TaskModal key={shown?.id ?? "none"} task={shown} users={users} onClose={() => { setSel(null); setFocusDismissed(true); }} onSaved={() => mutate()} />
      <NewTask open={creating} users={users} onClose={() => setCreating(false)} onSaved={() => mutate()} />
    </Card>
  );
}

function TaskModal({ task, users, onClose, onSaved }: { task: Task | null; users: User[]; onClose: () => void; onSaved: () => void }) {
  const { me, can } = useSession();
  const { run, busy } = useAction();
  const [notes, setNotes] = useState(task?.completion_notes ?? "");
  const [evidence, setEvidence] = useState<number[]>(task?.evidence_ids ?? []);
  const { data: ev } = useSWR<Evidence[]>(task && can("evidence:read") ? "/evidence" : null);
  if (!task) return null;
  const editable = can("remediation:manage");
  const isAssignee = task.assignee_id === me?.user.id;
  const patch = async (body: Record<string, unknown>, ok: string) => {
    const r = await run("p", () => api.patch<Task>(`/tasks/${task.id}`, body), ok);
    if (r) { onSaved(); onClose(); }
  };
  return (
    <Modal open onClose={onClose} title={task.title} wide>
      <div className="space-y-4 text-sm">
        {task.description && <p className="whitespace-pre-line leading-relaxed text-text-2">{task.description}</p>}
        <div className="flex flex-wrap gap-3 text-xs text-text-3">
          <span>Status: <b className="text-text">{label(task.status)}</b></span><span>Priority: {task.priority}</span><span>Due {fmtDate(task.due_date)}</span>
          <span>Assignee: {task.assignee ?? "—"}</span>{task.completed_at && <span>Completed {fmtDate(task.completed_at, true)} (verified by user #{task.verified_by_id})</span>}
        </div>
        {editable && !["completed", "cancelled"].includes(task.status) && (
          <>
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Reassign"><Select value={task.assignee_id ?? ""} onChange={(e) => patch({ assignee_id: Number(e.target.value) }, "Task reassigned")} options={users.filter((u) => u.is_active).map((u) => ({ value: u.id, label: u.full_name }))} /></Field>
              <Field label="Priority"><Select value={task.priority} onChange={(e) => patch({ priority: e.target.value }, "Priority updated")} options={["Low", "Medium", "High", "Critical"]} /></Field>
              <Field label="Due date"><Input type="date" defaultValue={task.due_date ?? ""} onBlur={(e) => e.target.value && e.target.value !== task.due_date && patch({ due_date: e.target.value }, "Due date updated")} /></Field>
            </div>
            <Field label="Completion notes / evidence summary"><Textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            {ev && ev.length > 0 && (
              <Field label="Link evidence">
                <div className="scroll-thin max-h-40 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
                  {ev.map((x) => <label key={x.id} className="flex items-center gap-2 text-xs"><input type="checkbox" className="accent-cyan" checked={evidence.includes(x.id)} onChange={() => setEvidence(evidence.includes(x.id) ? evidence.filter((i) => i !== x.id) : [...evidence, x.id])} />{x.filename} {x.verified && <Badge color="#0aac23">Verified</Badge>}</label>)}
                </div>
              </Field>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              {task.status === "open" && <Button loading={busy === "p"} onClick={() => patch({ status: "in_progress" }, "Task started")}>Start work</Button>}
              {["open", "in_progress"].includes(task.status) && (
                <Button variant="primary" loading={busy === "p"} disabled={!notes.trim() && !evidence.length}
                  onClick={() => patch({ status: "pending_verification", completion_notes: notes, evidence_ids: evidence }, "Submitted for verification")}>Submit for verification</Button>
              )}
              {task.status === "pending_verification" && (
                <>
                  <Button loading={busy === "p"} onClick={() => patch({ status: "in_progress" }, "Returned to assignee")}>Return to assignee</Button>
                  <Button variant="primary" loading={busy === "p"} disabled={isAssignee} title={isAssignee ? "The assignee cannot verify their own task" : undefined}
                    onClick={() => patch({ status: "completed", completion_notes: notes, evidence_ids: evidence }, "Verified and completed")}>Verify & complete</Button>
                </>
              )}
              <Button variant="danger" loading={busy === "p"} onClick={() => patch({ status: "cancelled", completion_notes: notes || "Cancelled" }, "Task cancelled")}>Cancel task</Button>
            </div>
            {task.status === "pending_verification" && isAssignee && <p className="text-xs text-text-3">Waiting for a different team member to verify completion.</p>}
          </>
        )}
        {task.completion_notes && ["completed", "cancelled"].includes(task.status) && <p className="text-text-2">Notes: {task.completion_notes}</p>}
      </div>
    </Modal>
  );
}

function NewTask({ open, users, onClose, onSaved }: { open: boolean; users: User[]; onClose: () => void; onSaved: () => void }) {
  const { run, busy } = useAction();
  const [f, setF] = useState({ title: "", description: "", assignee_id: "", priority: "Medium", due_date: "" });
  const submit = async () => {
    const r = await run("c", () => api.post("/tasks", { ...f, assignee_id: f.assignee_id ? Number(f.assignee_id) : null, due_date: f.due_date || null, source_type: "manual" }), "Task created");
    if (r) { onSaved(); onClose(); setF({ title: "", description: "", assignee_id: "", priority: "Medium", due_date: "" }); }
  };
  return (
    <Modal open={open} onClose={onClose} title="New remediation task"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={f.title.length < 3} loading={busy === "c"} onClick={submit}>Create</Button></>}>
      <div className="space-y-3">
        <Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Description"><Textarea rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Assignee"><Select value={f.assignee_id} onChange={(e) => setF({ ...f, assignee_id: e.target.value })} placeholder="Unassigned" options={users.filter((u) => u.is_active).map((u) => ({ value: u.id, label: u.full_name }))} /></Field>
          <Field label="Priority"><Select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} options={["Low", "Medium", "High", "Critical"]} /></Field>
          <Field label="Due date"><Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
        </div>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- obligation library
function Library({ onAdded }: { onAdded: () => void }) {
  const { jurisdiction } = useJurisdiction();
  const users = useUsers();
  const { can } = useSession();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<number[]>([]);
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("90");
  const { run, busy } = useAction();
  useEffect(() => { const t = setTimeout(() => { setQuery(q); setPage(1); }, 350); return () => clearTimeout(t); }, [q]);
  const { data, error, isLoading } = useSWR<Paged<Obligation>>(`/obligation-library${qs({ q: query, jurisdiction: jurisdiction === "ALL" ? "" : jurisdiction, page, page_size: 25 })}`);
  const add = async () => {
    const r = await run("add", () => api.post<{ added: number; skipped_existing: number }>("/register", { obligation_ids: sel, owner_id: owner ? Number(owner) : null, due_in_days: due ? Number(due) : null }));
    if (r) { setSel([]); onAdded(); alertAdded(r); }
  };
  const [msg, setMsg] = useState("");
  const alertAdded = (r: { added: number; skipped_existing: number }) => setMsg(`${r.added} obligation(s) added to the register${r.skipped_existing ? `, ${r.skipped_existing} already present` : ""}.`);
  return (
    <Card pad={false} title="Obligation library" subtitle="Obligations extracted from ingested regulation texts. Add them to your organisation's register to track ownership and deadlines.">
      <div className="flex flex-wrap items-end gap-2 border-b border-line p-3">
        <Input aria-label="Search obligations" placeholder="Search obligation text…" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-sm" />
        {can("obligations:manage") && <>
          <Select aria-label="Owner for added obligations" className="w-48" value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Owner: unassigned" options={users.map((u) => ({ value: u.id, label: u.full_name }))} />
          <Select aria-label="Due in" className="w-36" value={due} onChange={(e) => setDue(e.target.value)} options={[{ value: "", label: "No due date" }, { value: "30", label: "Due in 30 d" }, { value: "90", label: "Due in 90 d" }, { value: "180", label: "Due in 180 d" }]} />
          <Button variant="primary" disabled={!sel.length} loading={busy === "add"} onClick={add}>Add {sel.length || ""} to register</Button>
        </>}
      </div>
      {msg && <p className="border-b border-line px-3 py-2 text-sm text-good" role="status">{msg}</p>}
      <div className="p-3">
        {error ? <ErrorState error={error} /> : isLoading || !data ? <Loading rows={6} /> : !data.items.length ? <EmptyState title="No obligations match" /> : (
          <>
            <Table head={["", "Regulation / clause", "Obligation", "Elements", "Confidence"]}>
              {data.items.map((o) => (
                <tr key={o.id}>
                  <td><input type="checkbox" aria-label={`Select obligation ${o.code}`} className="accent-cyan" checked={sel.includes(o.id)} disabled={!can("obligations:manage")} onChange={() => setSel(sel.includes(o.id) ? sel.filter((x) => x !== o.id) : [...sel, o.id])} /></td>
                  <td className="whitespace-nowrap text-xs"><JurisdictionBadge j={o.jurisdiction} /><div className="mt-1 font-mono text-cyan">{o.citation} {o.clause_ref}</div></td>
                  <td className="max-w-xl text-sm">{o.description}</td>
                  <td className="text-xs text-text-2">{o.elements.map((e) => e.label).join(", ") || "—"}</td>
                  <td className="text-xs tabular-nums">{o.confidence.toFixed(2)}</td>
                </tr>
              ))}
            </Table>
            <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      <div className="px-3 pb-3"><Disclaimer>Obligation extraction is rule-based (modal verbs, list inheritance, taxonomy elements). Review the clause text before relying on an extracted obligation.</Disclaimer></div>
    </Card>
  );
}
