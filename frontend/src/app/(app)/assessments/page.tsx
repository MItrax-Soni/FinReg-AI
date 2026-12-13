"use client";

import { ClipboardCheck, Play, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import useSWR from "swr";
import { Can, useJurisdiction } from "@/components/providers";
import {
  Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, JurisdictionBadge, Loading, Meter, Modal, OriginBadge, PageHeader,
  Pager, Table,
} from "@/components/ui";
import { api } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { fmtDate, label, STATUS_COLOR } from "@/lib/format";
import type { Assessment, PolicyDoc, Regulation } from "@/lib/types";

const STATUS_KEYS = ["Compliant", "Partially Compliant", "Non-Compliant", "Insufficient Evidence", "Not Assessed"];

export default function AssessmentsPage() {
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(false);
  const { data, error, isLoading, mutate } = useSWR<Paged<Assessment>>(`/assessments?page=${page}&page_size=25`,
    { refreshInterval: (d?: Paged<Assessment>) => (d?.items.some((a) => a.status === "queued" || a.status === "running") ? 3000 : 0) });
  return (
    <div>
      <PageHeader title="Compliance Assessment" icon={<ClipboardCheck className="h-5 w-5" />}
        subtitle="Gap analysis of internal policies against extracted regulatory obligations — every finding requires human review"
        actions={<Can perm="assessments:run"><Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setOpen(true)}>New assessment</Button></Can>} />
      <Card pad={false}>
        <div className="p-3">
          {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={6} /> : !data.items.length ? (
            <EmptyState title="No assessments yet">Upload policies in the Document Repository, then run an assessment against selected regulations.</EmptyState>
          ) : (
            <>
              <Table head={["Assessment", "Scope", "Status", "Documentary score", "Findings by status", "Created"]}>
                {data.items.map((a) => {
                  const sc = a.summary?.status_counts ?? {};
                  const total = Object.values(sc).reduce((x, y) => x + y, 0);
                  return (
                    <tr key={a.id}>
                      <td className="max-w-sm"><Link href={`/assessments/${a.id}`} className="font-medium hover:text-cyan">{a.name}</Link>
                        <div className="mt-0.5 flex flex-wrap gap-1"><OriginBadge origin={a.data_origin} />{a.llm_review && <Badge color="#a78bfa">LLM second opinion</Badge>}</div></td>
                      <td className="text-xs text-text-2"><JurisdictionBadge j={a.jurisdiction ?? undefined} /><div className="mt-1">{a.regulation_ids.length} regulation(s) · {a.policy_document_ids.length} policy doc(s)</div></td>
                      <td><Badge color={a.status === "completed" ? "#0aac23" : a.status === "failed" ? "#dc3c3d" : "#22d3ee"}>{label(a.status)}{a.progress?.stage && a.status === "running" ? ` · ${a.progress.stage}` : ""}</Badge>
                        {a.error && <div className="mt-1 max-w-56 text-xs text-[#ff9c9c]">{a.error.slice(0, 160)}</div>}</td>
                      <td className="w-40">{a.overall_score !== null ? <><div className="mb-1 text-sm font-semibold tabular-nums">{a.overall_score}%</div><Meter value={a.overall_score} /></> : <span className="text-text-3">—</span>}</td>
                      <td className="min-w-56">
                        {total > 0 && (
                          <div className="flex h-2 w-full overflow-hidden rounded-full bg-ink-700" role="img" aria-label={STATUS_KEYS.filter((k) => sc[k]).map((k) => `${k}: ${sc[k]}`).join(", ")}>
                            {STATUS_KEYS.filter((k) => sc[k]).map((k) => <div key={k} style={{ width: `${(100 * sc[k]) / total}%`, background: STATUS_COLOR[k] }} className="border-r-2 border-ink-850 last:border-r-0" title={`${k}: ${sc[k]}`} />)}
                          </div>
                        )}
                        <div className="mt-1 text-[11px] text-text-3">{STATUS_KEYS.filter((k) => sc[k]).map((k) => `${sc[k]} ${k}`).join(" · ")}</div>
                      </td>
                      <td className="whitespace-nowrap text-xs text-text-2">{fmtDate(a.created_at)}</td>
                    </tr>
                  );
                })}
              </Table>
              <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
            </>
          )}
        </div>
      </Card>
      <p className="mt-3 text-[11px] text-text-3">Score = mean of Compliant = 1, Partially Compliant = 0.5, Non-Compliant = 0 (Insufficient Evidence excluded). It measures documentary coverage of extracted obligations — not operating effectiveness, and not a compliance certification.</p>
      <NewAssessment open={open} onClose={() => setOpen(false)} onCreated={() => mutate()} />
    </div>
  );
}

function NewAssessment({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const router = useRouter();
  const { jurisdiction } = useJurisdiction();
  const [juris, setJuris] = useState<string>(jurisdiction === "ALL" ? "IN" : jurisdiction);
  const [name, setName] = useState("");
  const [regs, setRegs] = useState<number[]>([]);
  const [docs, setDocs] = useState<number[]>([]);
  const [llm, setLlm] = useState(false);
  const [filter, setFilter] = useState("");
  const { data: regList } = useSWR<Paged<Regulation>>(open ? `/regulations?jurisdiction=${juris}&page_size=200` : null);
  const { data: policies } = useSWR<PolicyDoc[]>(open ? "/policies" : null);
  const { data: status } = useSWR<{ provider: { generative: boolean; active: string } }>(open ? "/copilot/status" : null);
  const { run, busy } = useAction();
  const regItems = useMemo(() => (regList?.items ?? []).filter((r) => !filter || `${r.title} ${r.citation} ${r.category}`.toLowerCase().includes(filter.toLowerCase())), [regList, filter]);
  const toggle = (arr: number[], set: (v: number[]) => void, id: number) => set(arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]);
  const submit = async () => {
    const a = await run("create", () => api.post<Assessment>("/assessments", { name, regulation_ids: regs, policy_document_ids: docs, llm_review: llm }), "Assessment queued — results appear when matching completes");
    if (a) { onCreated(); onClose(); router.push(`/assessments/${a.id}`); }
  };
  return (
    <Modal open={open} onClose={onClose} title="New compliance assessment" wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={<Play className="h-4 w-4" />} disabled={name.length < 3 || !regs.length || !docs.length} loading={busy === "create"} onClick={submit}>Run assessment</Button></>}>
      <div className="space-y-4">
        <Field label="Assessment name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Q4 KYC policy vs RBI KYC Master Direction" /></Field>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <div className="mb-1 flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider text-text-3">Regulations ({regs.length})</span>
              <div className="flex gap-1">{["US", "IN"].map((j) => <button key={j} onClick={() => { setJuris(j); setRegs([]); }} className={`rounded px-2 py-0.5 text-xs ${juris === j ? "bg-cyan text-ink-950" : "bg-ink-700 text-text-2"}`}>{j}</button>)}</div>
            </div>
            <Input aria-label="Filter regulations" placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} className="mb-2" />
            <ul className="scroll-thin max-h-72 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
              {!regList && <Loading rows={3} />}
              {regItems.map((r) => (
                <li key={r.id}><label className="flex cursor-pointer gap-2 rounded px-1 py-1 text-sm hover:bg-ink-700/50">
                  <input type="checkbox" checked={regs.includes(r.id)} onChange={() => toggle(regs, setRegs, r.id)} className="mt-1 accent-cyan" />
                  <span><span className="font-mono text-xs text-cyan">{r.citation}</span> {r.title}</span>
                </label></li>
              ))}
            </ul>
          </div>
          <div>
            <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-text-3">Policy documents ({docs.length})</span>
            <ul className="scroll-thin max-h-[22rem] space-y-1 overflow-y-auto rounded-lg border border-line p-2">
              {!policies && <Loading rows={3} />}
              {policies && !policies.length && <li className="p-2 text-xs text-text-3">No policies uploaded. Add them in the Document Repository first.</li>}
              {policies?.map((p) => (
                <li key={p.id}><label className="flex cursor-pointer gap-2 rounded px-1 py-1 text-sm hover:bg-ink-700/50">
                  <input type="checkbox" checked={docs.includes(p.id)} onChange={() => toggle(docs, setDocs, p.id)} className="mt-1 accent-cyan" />
                  <span>{p.title}<span className="block text-[11px] text-text-3">{p.filename} · {label(p.policy_type)} · {p.section_count} sections</span></span>
                </label></li>
              ))}
            </ul>
          </div>
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={llm} disabled={!status?.provider.generative} onChange={(e) => setLlm(e.target.checked)} className="mt-1 accent-violet" />
          <span>Request an advisory LLM second opinion on high-risk gaps
            <span className="block text-xs text-text-3">{status?.provider.generative ? `Uses ${status.provider.active}; the rule-based status stands until a reviewer decides.` : "No generative provider configured — the assessment runs fully rule/embedding-based."}</span></span>
        </label>
        <Disclaimer>Findings are AI-assisted documentary gap indicators. They start as “pending review” and only update the obligation register after an authorised reviewer approves or modifies them.</Disclaimer>
      </div>
    </Modal>
  );
}
