"use client";

import { AlertOctagon, CalendarClock, ClipboardList, ExternalLink, Gauge, Radar, ShieldAlert, Timer } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
import { CategoryBars, SeverityTimeline, TrendLine } from "@/components/charts";
import { useJurisdiction } from "@/components/providers";
import { Badge, Card, EmptyState, ErrorState, JurisdictionBadge, Loading, Meter, OriginBadge, PageHeader, SeverityBadge, Stat, StatusBadge } from "@/components/ui";
import { daysUntil, fmtDate, relTime, SEV_COLOR, STATUS_COLOR } from "@/lib/format";

type Summary = {
  organization: { name: string; data_origin: string; jurisdictions: string[] };
  kpis: Record<string, number | null>;
  risk_distribution: { by_rating: Record<string, number>; by_category: Record<string, number> };
  finding_distribution: { by_status: Record<string, number>; by_risk: Record<string, number> };
  jurisdiction_status: { jurisdiction: string; assessment: string; score: number | null; assessed_at: string; status_counts: Record<string, number>; updates_30d: number }[];
  update_timeline: Record<string, string | number>[];
  compliance_trend: { date: string; score: number; name: string; jurisdiction: string | null }[];
  upcoming_deadlines: { type: string; id: number; due: string; overdue: boolean; title: string; owner?: string; status: string; escalation: number }[];
  critical_updates: { id: number; title: string; authority: string; severity: string; published: string; doc_type: string; url: string }[];
  data_freshness: { last_successful_sync: string | null; computed_at: string; note: string };
  health_methodology: string;
};

export default function CommandCenter() {
  const { data, error, isLoading, mutate } = useSWR<Summary>("/dashboard/summary", { refreshInterval: 120000 });
  const { jurisdiction } = useJurisdiction();
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (isLoading || !data) return <Loading rows={8} />;
  const k = data.kpis;
  const jStatus = data.jurisdiction_status.filter((j) => jurisdiction === "ALL" || j.jurisdiction === jurisdiction);
  const health = k.compliance_health;
  return (
    <div className="space-y-5">
      <PageHeader title="Command Center" icon={<Gauge className="h-5 w-5" />}
        subtitle={<span className="flex flex-wrap items-center gap-2">{data.organization.name}<OriginBadge origin={data.organization.data_origin} />
          <span className="text-text-3">· Feeds last synced {relTime(data.data_freshness.last_successful_sync)} · computed {fmtDate(data.data_freshness.computed_at)}</span></span>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Compliance health" value={health === null || health === undefined ? "—" : `${health}%`} accent="#22d3ee"
          sub={<span title={data.health_methodology}>Documentary coverage, pending review</span>} />
        <Stat label="Open findings" value={k.open_findings ?? 0} sub={`${k.critical_findings ?? 0} critical-risk`} accent={SEV_COLOR.Critical} icon={<AlertOctagon className="h-4 w-4 text-sev-critical" />} />
        <Stat label="Critical / high risks" value={`${k.critical_risks ?? 0} / ${k.high_risks ?? 0}`} sub="Residual rating, open risks" accent={SEV_COLOR.High} icon={<ShieldAlert className="h-4 w-4 text-sev-high" />} />
        <Stat label="Regulatory changes (30d)" value={k.regulatory_changes_30d ?? 0} sub={`${k.critical_changes_30d ?? 0} critical`} accent="#338ced" icon={<Radar className="h-4 w-4 text-series-us" />} />
        <Stat label="Pending actions" value={k.pending_actions ?? 0} sub={`${k.pending_reviews ?? 0} reviews · ${k.open_tasks ?? 0} tasks`} accent="#a78bfa" icon={<ClipboardList className="h-4 w-4 text-violet" />} />
        <Stat label="Overdue items" value={k.overdue_items ?? 0} sub="Obligations & tasks past due" accent={SEV_COLOR.Medium} icon={<Timer className="h-4 w-4 text-sev-medium" />} />
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Compliance score by assessment" subtitle="Each point is a completed assessment (documentary score)" className="xl:col-span-2">
          {data.compliance_trend.length ? (
            <TrendLine data={data.compliance_trend.map((d) => ({ ...d, label: fmtDate(d.date) }))} xKey="label" yKey="score" name="Score (%)"
              extra={(p) => String(p.name ?? "")} />
          ) : <EmptyState title="No completed assessments yet">Run a compliance assessment to populate this chart.</EmptyState>}
        </Card>
        <Card title="Findings by status" subtitle="All findings, including those pending review">
          {Object.keys(data.finding_distribution.by_status).length ? (
            <CategoryBars colors={STATUS_COLOR} data={Object.entries(data.finding_distribution.by_status).map(([name, value]) => ({ name, value }))} />
          ) : <EmptyState title="No findings yet" />}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Regulatory update timeline" subtitle="Updates per week by severity (last 12 weeks)" className="xl:col-span-2">
          {data.update_timeline.length ? <SeverityTimeline data={data.update_timeline} /> : <EmptyState title="No updates in the last 12 weeks" />}
        </Card>
        <Card title="Open risks by residual rating">
          {Object.keys(data.risk_distribution.by_rating).length ? (
            <CategoryBars colors={SEV_COLOR} data={["Critical", "High", "Moderate", "Low"].filter((r) => data.risk_distribution.by_rating[r])
              .map((name) => ({ name, value: data.risk_distribution.by_rating[name] }))} />
          ) : <EmptyState title="No open risks" />}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Jurisdiction status" subtitle="Latest completed single-jurisdiction assessment">
          {jStatus.length ? (
            <ul className="space-y-4">
              {jStatus.map((j) => (
                <li key={j.jurisdiction}>
                  <div className="flex items-center justify-between gap-2"><JurisdictionBadge j={j.jurisdiction} /><span className="text-lg font-semibold tabular-nums">{j.score ?? "—"}%</span></div>
                  <Meter value={j.score ?? 0} color={j.jurisdiction === "US" ? "#338ced" : "#e76624"} />
                  <p className="mt-1 truncate text-xs text-text-3" title={j.assessment}>{j.assessment} · {fmtDate(j.assessed_at)} · {j.updates_30d} update(s) in 30d</p>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="No single-jurisdiction assessments for this filter" />}
        </Card>
        <Card title="Critical & high regulatory updates" actions={<Link className="text-xs text-cyan hover:underline" href="/regulatory">View feed</Link>}>
          {data.critical_updates.length ? (
            <ul className="space-y-3">
              {data.critical_updates.slice(0, 6).map((u) => (
                <li key={u.id} className="text-sm">
                  <div className="flex items-center gap-2"><SeverityBadge level={u.severity} /><Badge>{u.authority}</Badge><span className="text-xs text-text-3">{fmtDate(u.published)}</span></div>
                  <a href={u.url} target="_blank" rel="noreferrer noopener" className="mt-1 line-clamp-2 hover:text-cyan">{u.title} <ExternalLink className="inline h-3 w-3" /></a>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="No critical or high updates in the last 30 days" />}
        </Card>
        <Card title="Upcoming & overdue deadlines" actions={<Link className="text-xs text-cyan hover:underline" href="/obligations">Register</Link>}>
          {data.upcoming_deadlines.length ? (
            <ul className="space-y-3">
              {data.upcoming_deadlines.slice(0, 7).map((d) => {
                const days = daysUntil(d.due);
                return (
                  <li key={`${d.type}-${d.id}`} className="flex gap-3 text-sm">
                    <CalendarClock className={`mt-0.5 h-4 w-4 shrink-0 ${d.overdue ? "text-sev-critical" : "text-text-3"}`} aria-hidden />
                    <div className="min-w-0">
                      <div className="line-clamp-2">{d.title}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-text-3">
                        <span className={d.overdue ? "text-[#ff9c9c]" : ""}>{d.overdue ? `${Math.abs(days ?? 0)} d overdue` : `due in ${days} d`}</span>
                        {d.owner && <span>· {d.owner}</span>}<StatusBadge status={d.status} />
                        {d.escalation > 0 && <Badge color={SEV_COLOR.High}>Escalation L{d.escalation}</Badge>}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : <EmptyState title="Nothing due" />}
        </Card>
      </div>
      <p className="text-[11px] text-text-3">{data.data_freshness.note} {data.health_methodology}</p>
    </div>
  );
}
