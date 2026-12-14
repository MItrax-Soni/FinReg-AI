"use client";

import { BarChart3, Download, FileDown, FlaskConical } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";
import { useSession } from "@/components/providers";
import { Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, Loading, OriginBadge, PageHeader, Pager, Select, StatusBadge, Table, Tabs, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { bytes, fmtDate, label } from "@/lib/format";
import type { Assessment, Audit } from "@/lib/types";

type Report = { id: number; report_type: string; title: string; format: string; parameters: Record<string, unknown>; size_bytes: number; checksum: string; created_at: string };
type SimResult = {
  label: string; detected_topics: string[]; parsed_obligation: { modality: string; subject: string; action: string; frequency: string | null; deadlines: string[] } | null;
  required_elements: { code: string; label: string }[];
  affected_obligations: { obligation_id: number; citation: string; clause: string; authority: string; description: string; similarity: number; in_register: boolean; register_status: string | null }[];
  impacted_controls: { control_id: number; code: string; description: string; owner: string | null; similarity: number }[];
  workload: { hours_by_activity: Record<string, number>; total_hours: number; estimated_person_weeks: number; breakdown: { element: string; treatment: string; hours: number; suggested_action: string }[]; method: string };
  assumptions: string[];
};
type Sim = { id: number; title: string; scenario: { change_text: string; jurisdiction: string | null; change_type: string }; result: SimResult; data_origin: string; created_at: string };

export default function AnalyticsPage() {
  const { can } = useSession();
  const [tab, setTab] = useState<"reports" | "simulation">(can("reports:generate") ? "reports" : "simulation");
  return (
    <div>
      <PageHeader title="Analytics & Reports" icon={<BarChart3 className="h-5 w-5" />} subtitle="Generate auditable PDF / CSV / Excel reports and run clearly-labelled hypothetical simulations" />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "reports", label: "Reports" }, { id: "simulation", label: "Simulation mode (hypothetical)" }]} />
      {tab === "reports" ? (can("reports:generate") ? <Reports /> : <EmptyState title="You do not have permission to generate reports" />)
        : can("simulation:run") ? <Simulation /> : <EmptyState title="You do not have permission to run simulations" />}
    </div>
  );
}

function Reports() {
  const { data: types } = useSWR<{ code: string; title: string }[]>("/reports/types");
  const { data: assessments } = useSWR<Paged<Assessment>>("/assessments?page_size=100");
  const { data: audits } = useSWR<Audit[]>("/audits");
  const [page, setPage] = useState(1);
  const { data: hist, error, mutate } = useSWR<Paged<Report>>(`/reports?page=${page}&page_size=20`);
  const [f, setF] = useState({ report_type: "executive_summary", format: "pdf", period_days: 90, jurisdiction: "", assessment_id: "", audit_id: "" });
  const { run, busy } = useAction();
  const generate = async () => {
    const body: Record<string, unknown> = { report_type: f.report_type, format: f.format, period_days: f.period_days };
    if (f.jurisdiction) body.jurisdiction = f.jurisdiction;
    if (f.assessment_id) body.assessment_id = Number(f.assessment_id);
    if (f.audit_id) body.audit_id = Number(f.audit_id);
    const r = await run("g", () => api.post<Report>("/reports", body), "Report generated");
    if (r) { mutate(); window.open(api.href(`/reports/${r.id}/download`), "_blank"); }
  };
  return (
    <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
      <Card title="Generate report">
        <div className="space-y-3">
          <Field label="Report type"><Select value={f.report_type} onChange={(e) => setF({ ...f, report_type: e.target.value })} options={(types ?? []).map((t) => ({ value: t.code, label: t.title }))} /></Field>
          <Field label="Format"><Select value={f.format} onChange={(e) => setF({ ...f, format: e.target.value })} options={[{ value: "pdf", label: "PDF" }, { value: "xlsx", label: "Excel (.xlsx)" }, { value: "csv", label: "CSV" }]} /></Field>
          <Field label="Period (days)"><Input type="number" min={1} max={1825} value={f.period_days} onChange={(e) => setF({ ...f, period_days: Number(e.target.value) })} /></Field>
          <Field label="Jurisdiction"><Select value={f.jurisdiction} onChange={(e) => setF({ ...f, jurisdiction: e.target.value })} options={[{ value: "", label: "US + India" }, { value: "US", label: "United States" }, { value: "IN", label: "India" }]} /></Field>
          {f.report_type === "gap_assessment" && <Field label="Assessment" hint="Defaults to the latest completed assessment"><Select value={f.assessment_id} onChange={(e) => setF({ ...f, assessment_id: e.target.value })} placeholder="Latest" options={(assessments?.items ?? []).filter((a) => a.status === "completed").map((a) => ({ value: a.id, label: a.name }))} /></Field>}
          {f.report_type === "audit_findings" && <Field label="Audit"><Select value={f.audit_id} onChange={(e) => setF({ ...f, audit_id: e.target.value })} placeholder="All audits" options={(audits ?? []).map((a) => ({ value: a.id, label: `${a.code} ${a.title}` }))} /></Field>}
          <Button variant="primary" className="w-full" icon={<FileDown className="h-4 w-4" />} loading={busy === "g"} onClick={generate}>Generate & download</Button>
          <p className="text-[11px] text-text-3">Every report carries its generation timestamp, data provenance labels and a decision-support disclaimer.</p>
        </div>
      </Card>
      <Card title="Report history" pad={false}><div className="p-3">
        {error ? <ErrorState error={error} /> : !hist ? <Loading rows={5} /> : (
          <>
            <Table head={["Report", "Format", "Parameters", "Size", "Generated", ""]} empty={!hist.items.length}>
              {hist.items.map((r) => (
                <tr key={r.id}>
                  <td className="text-sm">{r.title}</td><td><Badge>{r.format.toUpperCase()}</Badge></td>
                  <td className="text-xs text-text-3">{Object.entries(r.parameters ?? {}).map(([k, v]) => `${k}=${v}`).join(", ")}</td>
                  <td className="text-xs">{bytes(r.size_bytes)}</td><td className="whitespace-nowrap text-xs">{fmtDate(r.created_at, true)}</td>
                  <td><a href={api.href(`/reports/${r.id}/download`)}><Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />}>Download</Button></a></td>
                </tr>
              ))}
            </Table>
            <Pager page={hist.page} pages={hist.pages} total={hist.total} onPage={setPage} />
          </>
        )}
      </div></Card>
    </div>
  );
}

function Simulation() {
  const { data: list, mutate } = useSWR<Sim[]>("/simulations");
  const [sel, setSel] = useState<Sim | null>(null);
  const [f, setF] = useState({ title: "", change_text: "", jurisdiction: "IN", change_type: "new_requirement" });
  const { run, busy } = useAction();
  const go = async () => {
    const s = await run("r", () => api.post<Sim>("/simulations", { ...f, jurisdiction: f.jurisdiction || null }), "Simulation complete");
    if (s) { setSel(s); mutate(); }
  };
  const shown = sel ?? list?.[0] ?? null;
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm text-[#ffd0b8]"><FlaskConical className="mr-1 inline h-4 w-4" /><b>Simulation mode.</b> Scenarios are hypothetical and are stored separately, labelled “Hypothetical simulation”. They never alter the regulation library, register or findings.</div>
      <div className="grid gap-4 xl:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="New scenario">
            <div className="space-y-3">
              <Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="e.g. KYC re-verification tightened to 12 months" /></Field>
              <Field label="Hypothetical regulatory text" hint="Write it as a requirement, e.g. “Regulated entities shall …”"><Textarea rows={6} value={f.change_text} onChange={(e) => setF({ ...f, change_text: e.target.value })} /></Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Jurisdiction"><Select value={f.jurisdiction} onChange={(e) => setF({ ...f, jurisdiction: e.target.value })} options={[{ value: "IN", label: "India" }, { value: "US", label: "United States" }, { value: "", label: "Both" }]} /></Field>
                <Field label="Change type"><Select value={f.change_type} onChange={(e) => setF({ ...f, change_type: e.target.value })} options={["new_requirement", "amendment", "tightened_deadline", "new_threshold"].map((v) => ({ value: v, label: label(v) }))} /></Field>
              </div>
              <Button variant="ai" className="w-full" disabled={f.title.length < 3 || f.change_text.length < 20} loading={busy === "r"} onClick={go}>Run impact simulation</Button>
            </div>
          </Card>
          <Card title="Previous simulations" pad={false}>
            <ul className="p-2">{(list ?? []).map((s) => <li key={s.id}><button onClick={() => setSel(s)} className={`w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-ink-700/60 ${shown?.id === s.id ? "bg-ink-700" : ""}`}>{s.title}<div className="text-[11px] text-text-3">{fmtDate(s.created_at, true)}</div></button></li>)}
              {list && !list.length && <li className="p-2 text-xs text-text-3">None yet.</li>}</ul>
          </Card>
        </div>
        {!shown ? <Card><EmptyState title="Run a scenario to see its estimated impact" /></Card> : <SimView s={shown} />}
      </div>
    </div>
  );
}

function SimView({ s }: { s: Sim }) {
  const r = s.result;
  return (
    <Card title={s.title} subtitle={<span className="flex items-center gap-2"><OriginBadge origin={s.data_origin} />{r.label}</span>}>
      <div className="space-y-4 text-sm">
        <blockquote className="border-l-2 border-violet/60 pl-3 italic text-text-2">{s.scenario.change_text}</blockquote>
        <div className="flex flex-wrap gap-2 text-xs">{r.detected_topics.map((t) => <Badge key={t}>{label(t)}</Badge>)}
          {r.parsed_obligation && <span className="text-text-3">Parsed: {r.parsed_obligation.modality} · {r.parsed_obligation.frequency ?? "no frequency"} {r.parsed_obligation.deadlines?.join(", ")}</span>}</div>
        <div className="grid gap-3 md:grid-cols-3">
          <div className="panel p-3"><div className="text-[11px] uppercase text-text-3">Potentially affected obligations</div><div className="text-2xl font-semibold">{r.affected_obligations.length}</div></div>
          <div className="panel p-3"><div className="text-[11px] uppercase text-text-3">Related internal controls</div><div className="text-2xl font-semibold">{r.impacted_controls.length}</div></div>
          <div className="panel p-3"><div className="text-[11px] uppercase text-text-3">Indicative effort</div><div className="text-2xl font-semibold">{r.workload.total_hours} h</div><div className="text-xs text-text-3">≈ {r.workload.estimated_person_weeks} person-weeks</div></div>
        </div>
        {r.workload.breakdown.length > 0 && <section><h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Required elements & treatment</h4>
          <Table head={["Element", "Treatment", "Hours", "Suggested action"]}>{r.workload.breakdown.map((b) => <tr key={b.element}><td>{b.element}</td><td className="text-xs">{b.treatment}</td><td className="tabular-nums">{b.hours}</td><td className="text-xs text-text-2">{b.suggested_action}</td></tr>)}</Table></section>}
        <section><h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Potentially affected obligations</h4>
          {!r.affected_obligations.length ? <p className="text-text-3">No existing obligation passed the similarity threshold.</p> : (
            <Table head={["Reference", "Obligation", "Similarity", "Register"]}>{r.affected_obligations.map((o) => <tr key={o.obligation_id}><td className="whitespace-nowrap font-mono text-xs text-cyan">{o.citation} {o.clause}</td><td className="max-w-md text-xs">{o.description}</td><td className="tabular-nums text-xs">{o.similarity.toFixed(2)}</td><td>{o.in_register ? <StatusBadge status={o.register_status} /> : <span className="text-xs text-text-3">Not tracked</span>}</td></tr>)}</Table>
          )}</section>
        {r.impacted_controls.length > 0 && <section><h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-text-3">Related internal controls</h4>
          <ul className="space-y-1 text-xs">{r.impacted_controls.map((c) => <li key={c.control_id}><span className="font-mono">{c.code}</span> {c.description} <span className="text-text-3">({c.similarity.toFixed(2)})</span></li>)}</ul></section>}
        <p className="text-xs text-text-3">{r.workload.method}</p>
        <ul className="list-disc pl-5 text-xs text-text-3">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
        <Disclaimer>Hypothetical scenario analysis for planning only. It does not describe any real regulatory change.</Disclaimer>
      </div>
    </Card>
  );
}
