"use client";

import { ArrowLeft, FileDown } from "lucide-react";
import Link from "next/link";
import { use, useMemo, useState } from "react";
import useSWR from "swr";
import { CategoryBars } from "@/components/charts";
import { FindingModal } from "@/components/finding";
import { Can } from "@/components/providers";
import { Badge, Button, Card, Disclaimer, EmptyState, ErrorState, JurisdictionBadge, Loading, Meter, OriginBadge, PageHeader, Select, SeverityBadge, Stat, StatusBadge, Table } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate, label, RISK_ORDER, SEV_COLOR, STATUS_COLOR } from "@/lib/format";
import type { Assessment, Finding } from "@/lib/types";

export default function AssessmentDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const running = (a?: Assessment) => a?.status === "queued" || a?.status === "running";
  const { data: a, error, mutate } = useSWR<Assessment>(`/assessments/${id}`, { refreshInterval: (d?: Assessment) => (running(d) ? 2500 : 0) });
  const [status, setStatus] = useState("");
  const [risk, setRisk] = useState("");
  const [review, setReview] = useState("");
  const [topic, setTopic] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const { data: findings, mutate: mutF } = useSWR<Finding[]>(a?.status === "completed" ? `/assessments/${id}/findings` : null);
  const { run, busy } = useAction();
  const filtered = useMemo(() => (findings ?? []).filter((f) => (!status || f.status === status) && (!risk || f.risk_level === risk)
    && (!review || f.reviewer_status === review) && (!topic || f.topics?.includes(topic))), [findings, status, risk, review, topic]);
  const topics = useMemo(() => [...new Set((findings ?? []).flatMap((f) => f.topics ?? []))].sort(), [findings]);
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (!a) return <Loading rows={8} />;
  const s = a.summary ?? {};
  const pending = (findings ?? []).filter((f) => f.reviewer_status === "pending").length;
  const report = async () => {
    const r = await run("rep", () => api.post<{ id: number }>("/reports", { report_type: "gap_assessment", format: "pdf", assessment_id: a.id }), "Gap analysis report generated");
    if (r) window.open(api.href(`/reports/${r.id}/download`), "_blank");
  };
  return (
    <div>
      <Link href="/assessments" className="mb-3 inline-flex items-center gap-1 text-xs text-text-3 hover:text-text"><ArrowLeft className="h-3.5 w-3.5" /> All assessments</Link>
      <PageHeader title={a.name}
        subtitle={<span className="flex flex-wrap items-center gap-2"><JurisdictionBadge j={a.jurisdiction ?? undefined} /><OriginBadge origin={a.data_origin} />
          <span className="text-text-3">{a.methodology_version} · started {fmtDate(a.started_at, true)}{a.completed_at ? ` · completed ${fmtDate(a.completed_at, true)}` : ""}</span></span>}
        actions={a.status === "completed" && <Can perm="reports:generate"><Button icon={<FileDown className="h-4 w-4" />} loading={busy === "rep"} onClick={report}>Gap analysis report (PDF)</Button></Can>} />

      {running(a) && (
        <Card><div className="flex items-center gap-3 text-sm"><span className="h-2 w-2 animate-pulse rounded-full bg-cyan" />
          Assessment {a.status} — stage: <b>{a.progress?.stage ?? "queued"}</b>{a.progress?.obligations ? ` · ${a.progress.obligations} obligations vs ${a.progress.policy_sections} policy sections` : ""}</div></Card>
      )}
      {a.status === "failed" && <ErrorState error={new Error(`Assessment failed: ${a.error ?? "unknown error"}`)} />}

      {a.status === "completed" && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Documentary score" value={a.overall_score !== null ? `${a.overall_score}%` : "—"} sub={<Meter value={a.overall_score ?? 0} />} />
            <Stat label="Obligations assessed" value={s.obligations_assessed ?? 0} sub={`${s.policy_sections ?? 0} policy sections`} />
            <Stat label="Evidence coverage" value={`${a.coverage ?? 0}%`} sub="Obligations with matched policy text" />
            <Stat label="Missing control elements" value={s.missing_controls ?? 0} accent={SEV_COLOR.High} sub={`${s.critical_findings ?? 0} critical-risk findings`} />
            <Stat label="Pending human review" value={pending} accent={SEV_COLOR.Medium} sub={s.llm_reviewed ? `${s.llm_reviewed} LLM-reviewed · ${s.llm_disagreements} disagreements` : "No LLM second opinion"} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Findings by status"><CategoryBars height={170} colors={STATUS_COLOR} data={Object.entries(s.status_counts ?? {}).map(([name, value]) => ({ name, value }))} /></Card>
            <Card title="Findings by residual risk"><CategoryBars height={170} colors={SEV_COLOR} data={RISK_ORDER.filter((r) => s.risk_counts?.[r]).map((r) => ({ name: r, value: s.risk_counts![r] }))} /></Card>
          </div>
          <Card pad={false} title="Findings" subtitle="Sorted by residual risk. Open a finding to see evidence, approve/modify/reject it, and raise tasks or risks.">
            <div className="flex flex-wrap gap-2 border-b border-line p-3">
              <Select aria-label="Status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value)} placeholder="Any status" options={Object.keys(STATUS_COLOR)} />
              <Select aria-label="Risk" className="w-36" value={risk} onChange={(e) => setRisk(e.target.value)} placeholder="Any risk" options={[...RISK_ORDER]} />
              <Select aria-label="Review" className="w-40" value={review} onChange={(e) => setReview(e.target.value)} placeholder="Any review state" options={["pending", "approved", "modified", "rejected"].map((v) => ({ value: v, label: label(v) }))} />
              <Select aria-label="Topic" className="w-48" value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="Any topic" options={topics.map((t) => ({ value: t, label: label(t) }))} />
            </div>
            <div className="p-3">
              {!findings ? <Loading rows={6} /> : !findings.length ? <EmptyState title="No obligations were assessed" /> : (
                <Table head={["Requirement", "Status", "Risk", "Missing elements", "Review", ""]} empty={!filtered.length}>
                  {filtered.map((f) => (
                    <tr key={f.id} className="cursor-pointer" onClick={() => setOpen(f.id)}>
                      <td className="max-w-lg"><div className="font-mono text-xs text-cyan">{f.regulatory_reference?.citation} {f.regulatory_reference?.clause}</div>
                        <div className="line-clamp-2 text-sm">{f.regulatory_reference?.obligation_text}</div></td>
                      <td><StatusBadge status={f.status} /></td>
                      <td><SeverityBadge level={f.risk_level} /><div className="mt-0.5 text-[11px] text-text-3">score {f.risk_score}</div></td>
                      <td className="max-w-xs text-xs text-text-2">{f.missing_elements.map((e) => e.label).join(", ") || "—"}</td>
                      <td><Badge color={f.reviewer_status === "pending" ? "#fbb315" : f.reviewer_status === "rejected" ? "#dc3c3d" : "#0aac23"}>{label(f.reviewer_status)}</Badge></td>
                      <td><Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); setOpen(f.id); }}>Open</Button></td>
                    </tr>
                  ))}
                </Table>
              )}
            </div>
          </Card>
          {s.scoring_note && <Disclaimer>{s.scoring_note} Decision support only — not a compliance certification or legal opinion.</Disclaimer>}
        </div>
      )}
      <FindingModal id={open} onClose={() => setOpen(null)} onChanged={() => { mutF(); mutate(); }} />
    </div>
  );
}
