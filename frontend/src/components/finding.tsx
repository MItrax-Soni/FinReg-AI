"use client";

import { CheckCircle2, ExternalLink, ListTodo, ShieldAlert, XCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { useSession } from "@/components/providers";
import { Badge, Button, Disclaimer, ErrorState, Field, Input, Loading, Modal, OriginBadge, Select, SeverityBadge, StatusBadge, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate, label } from "@/lib/format";
import type { Finding, Obligation, Risk, Task, User } from "@/lib/types";

type FindingDetail = Finding & {
  obligation: Obligation;
  mappings: { rank: number; combined_score: number; semantic_score: number; lexical_score: number; taxonomy_score: number; method: string | null; section: { id: number; ref: string; title: string; document_id: number } | null }[];
  remediation_tasks: Task[];
};

const STATUSES = ["Compliant", "Partially Compliant", "Non-Compliant", "Insufficient Evidence", "Not Assessed"];

export function FindingModal({ id, onClose, onChanged }: { id: number | null; onClose: () => void; onChanged?: () => void }) {
  return (
    <Modal open={id !== null} onClose={onClose} title={id ? `Finding #${id}` : "Finding"} wide>
      {id !== null && <FindingBody id={id} onChanged={onChanged} />}
    </Modal>
  );
}

function FindingBody({ id, onChanged }: { id: number; onChanged?: () => void }) {
  const { data: f, error, isLoading, mutate } = useSWR<FindingDetail>(`/findings/${id}`);
  const { can } = useSession();
  const { data: users } = useSWR<User[]>(can("obligations:read") ? "/admin/users" : null);
  const { run, busy } = useAction();
  const [decision, setDecision] = useState<"approved" | "rejected" | "modified">("approved");
  const [newStatus, setNewStatus] = useState("");
  const [newRisk, setNewRisk] = useState("");
  const [notes, setNotes] = useState("");
  const [assignee, setAssignee] = useState("");
  const [due, setDue] = useState(30);
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (isLoading || !f) return <Loading rows={8} />;
  const ref = f.regulatory_reference;
  const rd = f.risk_detail;
  const refresh = () => { mutate(); onChanged?.(); };
  const review = async () => {
    const ok = await run("review", () => api.post(`/findings/${f.id}/review`, {
      decision, notes, status: decision === "modified" ? newStatus : null, risk_level: decision === "modified" && newRisk ? newRisk : null,
    }), `Finding ${decision}`);
    if (ok) { setNotes(""); refresh(); }
  };
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={f.status} />
        {f.ai_status !== f.status && <span className="text-xs text-text-3">(engine said: {f.ai_status})</span>}
        <span className="text-xs text-text-3">Residual risk</span><SeverityBadge level={f.risk_level} />
        <Badge title="Model confidence in this status">Confidence {Math.round(f.confidence * 100)}%</Badge>
        <Badge color={f.reviewer_status === "pending" ? "#fbb315" : f.reviewer_status === "rejected" ? "#dc3c3d" : "#0aac23"}>Review: {label(f.reviewer_status)}</Badge>
      </div>

      {ref && (
        <section>
          <H>Regulatory requirement</H>
          <p className="leading-relaxed">{ref.obligation_text}</p>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-text-3">
            <span>{ref.authority} — {ref.regulation}</span><span className="font-mono text-cyan">{ref.citation} {ref.clause}</span>
            {ref.version && <span>· {ref.version}</span>}{ref.effective_date && <span>· effective {fmtDate(ref.effective_date)}</span>}
            <OriginBadge origin={ref.verification_status} />
            {ref.url && <a href={ref.url} target="_blank" rel="noreferrer noopener" className="text-cyan hover:underline">official source <ExternalLink className="inline h-3 w-3" /></a>}
          </p>
        </section>
      )}

      <section className="grid gap-4 md:grid-cols-2">
        <div>
          <H>Required elements found ({f.covered_elements.length})</H>
          <ul className="space-y-1.5">
            {f.covered_elements.map((e) => (
              <li key={e.code} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good" aria-label="Found" />
                <span>{e.label}<span className="block text-xs text-text-3">matched by {e.matched_by}{e.evidence ? ` — “${e.evidence.slice(0, 140)}”` : ""}</span></span></li>
            ))}
            {!f.covered_elements.length && <li className="text-text-3">None</li>}
          </ul>
        </div>
        <div>
          <H>Missing elements ({f.missing_elements.length})</H>
          <ul className="space-y-1.5">
            {f.missing_elements.map((e) => <li key={e.code} className="flex gap-2"><XCircle className="mt-0.5 h-4 w-4 shrink-0 text-sev-critical" aria-label="Missing" />{e.label}</li>)}
            {!f.missing_elements.length && <li className="text-text-3">None</li>}
          </ul>
        </div>
      </section>

      <section>
        <H>Policy evidence (best-matching sections)</H>
        {!f.evidence.length ? <p className="text-text-3">No policy section matched this obligation above the evidence threshold.</p> : (
          <ul className="space-y-2">
            {f.evidence.map((e, i) => (
              <li key={i} className="rounded-lg border border-line bg-ink-900/50 p-2.5">
                <div className="mb-1 flex items-center justify-between text-xs text-text-3"><span><Link href={`/documents?doc=${e.document_id}`} className="text-cyan hover:underline">{e.section_ref} {e.section_title}</Link></span><span>match {e.score.toFixed(2)}</span></div>
                <p className="text-text-2">“{e.excerpt}”</p>
              </li>
            ))}
          </ul>
        )}
        {f.mappings.length > 0 && (
          <details className="mt-2 text-xs text-text-3">
            <summary className="cursor-pointer">Mapping scores (hybrid semantic / lexical / taxonomy)</summary>
            <table className="mt-2 w-full">
              <thead><tr className="text-left"><th>#</th><th>Section</th><th>Combined</th><th>Semantic</th><th>Lexical</th><th>Taxonomy</th></tr></thead>
              <tbody>{f.mappings.map((m) => (
                <tr key={m.rank} className="tabular-nums"><td>{m.rank}</td><td>{m.section ? `${m.section.ref} ${m.section.title}` : "—"}</td>
                  <td>{m.combined_score.toFixed(3)}</td><td>{m.semantic_score.toFixed(3)}</td><td>{m.lexical_score.toFixed(3)}</td><td>{m.taxonomy_score.toFixed(3)}</td></tr>
              ))}</tbody>
            </table>
          </details>
        )}
      </section>

      <section><H>Rationale</H><p className="leading-relaxed text-text-2">{f.rationale}</p></section>

      {rd && (
        <section>
          <H>Risk (likelihood × impact)</H>
          <div className="flex flex-wrap gap-4 text-sm">
            <span>Inherent: L{rd.likelihood} × I{rd.impact} = <b>{rd.inherent_score}</b> <SeverityBadge level={rd.inherent_rating} /></span>
            <span>Control effectiveness: {Math.round(rd.control_effectiveness * 100)}%</span>
            <span>Residual: L{rd.residual_likelihood} × I{rd.residual_impact} = <b>{rd.residual_score}</b> <SeverityBadge level={rd.residual_rating} /></span>
          </div>
          <ul className="mt-1 text-xs text-text-3">{rd.factors.map((x, i) => <li key={i}>{label(String(x.factor ?? ""))}: {String(x.value ?? "")} → {String(x.effect ?? "")}</li>)}</ul>
        </section>
      )}

      {f.recommended_action && (
        <section>
          <H>Recommended action</H>
          <p className="leading-relaxed">{f.recommended_action}</p>
          <p className="mt-1 text-xs text-text-3">Basis: {f.recommendation_basis} · regulatory citation above</p>
        </section>
      )}

      {f.llm_opinion && (
        <section className="rounded-lg border border-violet/30 bg-violet/5 p-3">
          <H>Advisory LLM second opinion</H>
          {f.llm_opinion.error ? <p className="text-xs text-[#ff9c9c]">LLM review failed: {String(f.llm_opinion.error)}</p> : (
            <>
              <p className="text-sm">Suggested status: <StatusBadge status={String(f.llm_opinion.status ?? "")} /> {f.llm_opinion.disagrees && <Badge color="#f18a59">Disagrees with engine</Badge>}</p>
              {f.llm_opinion.rationale && <p className="mt-1 text-text-2">{String(f.llm_opinion.rationale)}</p>}
              <p className="mt-1 text-xs text-text-3">{String(f.llm_opinion.note ?? "")} ({String(f.llm_opinion.provider ?? "")} {String(f.llm_opinion.model ?? "")})</p>
            </>
          )}
        </section>
      )}

      {f.reviewed_at && (
        <p className="text-xs text-text-3">Reviewed {fmtDate(f.reviewed_at, true)} by {users?.find((u) => u.id === f.reviewed_by_id)?.full_name ?? `user #${f.reviewed_by_id}`}{f.reviewer_notes ? ` — “${f.reviewer_notes}”` : ""}</p>
      )}

      {can("findings:review") && (
        <section className="rounded-lg border border-line p-3">
          <H>Human review</H>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Decision"><Select value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}
              options={[{ value: "approved", label: "Approve engine status" }, { value: "modified", label: "Modify status" }, { value: "rejected", label: "Reject finding" }]} /></Field>
            {decision === "modified" && <>
              <Field label="Corrected status"><Select value={newStatus} onChange={(e) => setNewStatus(e.target.value)} placeholder="Select…" options={STATUSES} /></Field>
              <Field label="Risk level (optional)"><Select value={newRisk} onChange={(e) => setNewRisk(e.target.value)} placeholder="Keep" options={["Low", "Moderate", "High", "Critical"]} /></Field>
            </>}
          </div>
          <div className="mt-3"><Field label={decision === "rejected" ? "Reason (required)" : "Reviewer notes"}><Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field></div>
          <div className="mt-3 flex justify-end">
            <Button variant="primary" loading={busy === "review"} disabled={(decision === "modified" && !newStatus) || (decision === "rejected" && !notes.trim())} onClick={review}>Submit review</Button>
          </div>
        </section>
      )}

      {(can("risks:manage") || can("remediation:manage")) && (
        <section className="rounded-lg border border-line p-3">
          <H>Follow-up actions</H>
          <div className="flex flex-wrap items-end gap-3">
            {users && <Field label="Owner / assignee"><Select className="w-56" value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="Me" options={users.filter((u) => u.is_active).map((u) => ({ value: u.id, label: `${u.full_name} (${u.role_display})` }))} /></Field>}
            <Field label="Due in (days)"><Input type="number" min={1} max={365} className="w-28" value={due} onChange={(e) => setDue(Number(e.target.value))} /></Field>
            {can("remediation:manage") && <Button icon={<ListTodo className="h-4 w-4" />} loading={busy === "task"}
              onClick={async () => { const t = await run("task", () => api.post<Task>(`/findings/${f.id}/remediation`, { assignee_id: assignee ? Number(assignee) : null, due_in_days: due }), "Remediation task created"); if (t) refresh(); }}>Create remediation task</Button>}
            {can("risks:manage") && <Button icon={<ShieldAlert className="h-4 w-4" />} loading={busy === "risk"}
              onClick={async () => { const r = await run("risk", () => api.post<Risk>(`/findings/${f.id}/risk`, { owner_id: assignee ? Number(assignee) : null }), "Risk added to the risk register"); if (r) refresh(); }}>Add to risk register</Button>}
          </div>
          {f.remediation_tasks.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs">
              {f.remediation_tasks.map((t) => <li key={t.id}><Link href={`/obligations?tab=remediation&task=${t.id}`} className="text-cyan hover:underline">{t.title}</Link> · {t.assignee} · due {fmtDate(t.due_date)} · {label(t.status)}</li>)}
            </ul>
          )}
        </section>
      )}
      <Disclaimer />
    </div>
  );
}

const H = ({ children }: { children: React.ReactNode }) => <h4 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-text-3">{children}</h4>;
