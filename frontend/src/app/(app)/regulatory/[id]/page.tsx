"use client";

import { ArrowLeft, BadgeCheck, ExternalLink, GitCompare, History, MessageSquareText } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { Can } from "@/components/providers";
import {
  Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Input, JurisdictionBadge, Loading, OriginBadge, PageHeader, Select,
  SeverityBadge, StatusBadge, Table, Tabs,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate, label, pct, relTime } from "@/lib/format";
import type { Clause, Factor, Obligation, Regulation, Update, Version } from "@/lib/types";

type Detail = Regulation & { versions: Version[]; obligation_count: number; related_updates: Update[] };
type Change = {
  change_type: string; old_ref: string | null; new_ref: string | null; old_text: string | null; new_text: string | null; similarity: number;
  diff: { op: "equal" | "insert" | "delete"; text: string }[]; signals: { type: string; detail?: string; added?: string[]; removed?: string[] }[];
};
type Compare = {
  summary: Record<string, number>; severity: { level: string; score: number; factors: Factor[] }; changes: Change[];
  impacted_obligations: { obligation_id: number; code: string; clause_ref: string; description: string; is_active: boolean; register_entries: { id: number; status: string; owner: string | null }[] }[];
  from_version: { id: number; label: string; date: string }; to_version: { id: number; label: string; date: string };
};
type Tab = "text" | "versions" | "compare" | "obligations" | "updates";

export default function RegulationDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, isLoading, mutate } = useSWR<Detail>(`/regulations/${id}`);
  const [tab, setTab] = useState<Tab>("text");
  const { run, busy } = useAction();
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (isLoading || !data) return <Loading rows={8} />;
  const current = data.versions.find((v) => v.is_current) ?? data.versions[data.versions.length - 1];
  return (
    <div>
      <Link href="/regulatory?tab=library" className="mb-3 inline-flex items-center gap-1 text-xs text-text-3 hover:text-text"><ArrowLeft className="h-3.5 w-3.5" /> Regulation library</Link>
      <PageHeader title={data.title}
        subtitle={<span className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs">{data.citation}</span><JurisdictionBadge j={data.jurisdiction} />
          <Badge>{data.authority}</Badge><Badge>{label(data.category)}</Badge><OriginBadge origin={data.verification_status} /></span>}
        actions={<>
          {data.document_url && <a href={data.document_url} target="_blank" rel="noreferrer noopener"><Button icon={<ExternalLink className="h-4 w-4" />}>Official source</Button></a>}
          <Link href={`/copilot?q=${encodeURIComponent(`Summarise the key obligations in ${data.citation}`)}&regulation=${data.id}`}><Button variant="ai" icon={<MessageSquareText className="h-4 w-4" />}>Ask Copilot</Button></Link>
          {data.verification_status === "unverified_manual_upload" && (
            <Can perm="users:manage">
              <Button variant="primary" icon={<BadgeCheck className="h-4 w-4" />} loading={busy === "verify"}
                onClick={async () => { await run("verify", () => api.post(`/ingestion/regulations/${data.id}/verify`), "Marked as verified by administrator"); mutate(); }}>
                Verify against official source
              </Button>
            </Can>
          )}
        </>} />
      <div className="mb-4 grid gap-3 md:grid-cols-4">
        <Meta k="Last updated (source)" v={fmtDate(data.last_updated_date)} />
        <Meta k="Effective" v={fmtDate(data.effective_date)} />
        <Meta k="Versions tracked" v={String(data.versions.length)} />
        <Meta k="Active obligations" v={String(data.obligation_count)} />
      </div>
      {data.summary && <p className="mb-3 max-w-4xl text-sm leading-relaxed text-text-2">{data.summary}</p>}
      {!!data.warnings?.length && <div className="mb-3 space-y-1">{data.warnings.map((w, i) => <p key={i} className="text-xs text-sev-medium">⚠ {w}</p>)}</div>}
      {data.date_semantics && <p className="mb-4 text-xs text-text-3">Date semantics: {data.date_semantics}</p>}
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "text", label: "Current text" }, { id: "versions", label: "Version history", count: data.versions.length },
        { id: "compare", label: "Compare versions" }, { id: "obligations", label: "Obligations", count: data.obligation_count },
        { id: "updates", label: "Related updates", count: data.related_updates.length },
      ]} />
      {tab === "text" && current && <ClauseView regId={data.id} version={current} />}
      {tab === "text" && !current && <EmptyState title="No text has been ingested for this regulation" />}
      {tab === "versions" && <Versions versions={data.versions} />}
      {tab === "compare" && <CompareView regId={data.id} versions={data.versions} />}
      {tab === "obligations" && <Obligations regId={data.id} />}
      {tab === "updates" && (
        <Card pad={false}><div className="p-3">
          <Table head={["Published", "Title", "Type", "Severity"]} empty={!data.related_updates.length}>
            {data.related_updates.map((u) => (
              <tr key={u.id}>
                <td className="whitespace-nowrap text-xs">{fmtDate(u.publication_date)}</td>
                <td><a className="hover:text-cyan" href={u.url} target="_blank" rel="noreferrer noopener">{u.title}</a></td>
                <td className="text-xs">{u.doc_type}</td><td><SeverityBadge level={u.severity} /></td>
              </tr>
            ))}
          </Table>
        </div></Card>
      )}
    </div>
  );
}

const Meta = ({ k, v }: { k: string; v: string }) => (
  <div className="panel px-3 py-2"><div className="text-[11px] uppercase tracking-wider text-text-3">{k}</div><div className="mt-0.5 text-sm font-medium">{v}</div></div>
);

function ClauseView({ regId, version }: { regId: number; version: Version }) {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => { const t = setTimeout(() => setQuery(q), 300); return () => clearTimeout(t); }, [q]);
  const { data, error, isLoading } = useSWR<{ version: Version; clauses: Clause[] }>(`/regulations/${regId}/versions/${version.id}/clauses${query ? `?q=${encodeURIComponent(query)}` : ""}`);
  return (
    <Card title={`${version.version_label} · ${fmtDate(version.version_date)}`}
      subtitle={<>Retrieved {relTime(version.retrieved_at)} · checksum <span className="font-mono">{version.checksum.slice(0, 12)}</span>{version.source_note ? ` · ${version.source_note}` : ""}</>}
      actions={<Input aria-label="Search clauses" placeholder="Search within text…" value={q} onChange={(e) => setQ(e.target.value)} className="w-64" />}>
      {error ? <ErrorState error={error} /> : isLoading || !data ? <Loading rows={6} /> : !data.clauses.length ? <EmptyState title="No clauses match" /> : (
        <ol className="scroll-thin max-h-[65vh] space-y-3 overflow-y-auto pr-2">
          {data.clauses.map((c) => (
            <li key={c.id} id={`clause-${c.id}`} style={{ paddingLeft: `${Math.min(c.level, 4) * 14}px` }}>
              <div className="flex items-baseline gap-2">
                <span className="shrink-0 font-mono text-xs text-cyan">{c.clause_ref}</span>
                {c.heading && <span className="text-sm font-medium">{c.heading}</span>}
              </div>
              <p className="mt-0.5 whitespace-pre-line text-sm leading-relaxed text-text-2">{c.text}</p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function Versions({ versions }: { versions: Version[] }) {
  return (
    <Card title="Version timeline" subtitle="Each version is a separately retrieved snapshot from the official source (with checksum)">
      <ol className="relative ml-3 border-l border-line">
        {[...versions].reverse().map((v) => (
          <li key={v.id} className="mb-5 ml-5">
            <span className={`absolute -left-[7px] mt-1 h-3.5 w-3.5 rounded-full border-2 border-ink-850 ${v.is_current ? "bg-cyan" : "bg-ink-600"}`} aria-hidden />
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{v.version_label}</span>
              {v.is_current && <Badge color="#22d3ee">Current</Badge>}
              {v.severity && <SeverityBadge level={v.severity} />}
              <span className="text-xs text-text-3">{fmtDate(v.version_date)} · {v.clause_count} clauses</span>
            </div>
            {v.change_summary && (
              <p className="mt-1 text-xs text-text-2">
                {["added", "removed", "modified"].map((k) => `${v.change_summary?.[k] ?? 0} ${k}`).join(" · ")}
                {v.change_summary.threshold_changes ? ` · ${v.change_summary.threshold_changes} threshold change(s)` : ""}
              </p>
            )}
            <p className="mt-1 text-xs text-text-3">
              <a href={v.source_url} target="_blank" rel="noreferrer noopener" className="hover:text-cyan">{v.source_url}</a>
              {v.source_note && <> · {v.source_note}</>}
            </p>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function CompareView({ regId, versions }: { regId: number; versions: Version[] }) {
  const [from, setFrom] = useState(versions.length > 1 ? versions[versions.length - 2].id : 0);
  const [to, setTo] = useState(versions.length ? versions[versions.length - 1].id : 0);
  const [onlyChanged, setOnlyChanged] = useState("all");
  const key = versions.length > 1 && from && to && from !== to ? `/regulations/${regId}/compare?from_version=${from}&to_version=${to}` : null;
  const { data, error, isLoading } = useSWR<Compare>(key);
  const changes = useMemo(() => (data?.changes ?? []).filter((c) => onlyChanged === "all" || c.change_type === onlyChanged), [data, onlyChanged]);
  if (versions.length < 2) return <EmptyState title="Only one version has been retrieved" icon={<History className="h-8 w-8" />}>Comparison becomes available when the source publishes an amended version and it is ingested.</EmptyState>;
  const opts = versions.map((v) => ({ value: v.id, label: `${v.version_label} (${fmtDate(v.version_date)})` }));
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs text-text-3">From<Select className="mt-1 w-72" value={from} onChange={(e) => setFrom(Number(e.target.value))} options={opts} /></label>
          <GitCompare className="mb-2.5 h-4 w-4 text-text-3" aria-hidden />
          <label className="text-xs text-text-3">To<Select className="mt-1 w-72" value={to} onChange={(e) => setTo(Number(e.target.value))} options={opts} /></label>
          <label className="text-xs text-text-3">Show<Select className="mt-1 w-40" value={onlyChanged} onChange={(e) => setOnlyChanged(e.target.value)}
            options={[{ value: "all", label: "All changes" }, "added", "removed", "modified", "renumbered"]} /></label>
        </div>
      </Card>
      {from === to && <EmptyState title="Select two different versions" />}
      {error && <ErrorState error={error} />}
      {isLoading && <Loading rows={6} />}
      {data && (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="Change summary">
              <dl className="grid grid-cols-2 gap-2 text-sm">
                {["added", "removed", "modified", "renumbered", "threshold_changes", "obligations_strengthened", "date_changes"].map((k) => (
                  <div key={k} className="flex justify-between gap-2"><dt className="text-text-3">{label(k)}</dt><dd className="tabular-nums">{data.summary[k] ?? 0}</dd></div>
                ))}
                <div className="col-span-2 flex justify-between"><dt className="text-text-3">Changed text ratio</dt><dd>{pct((data.summary.changed_text_ratio ?? 0) * 100, 1)}</dd></div>
              </dl>
            </Card>
            <Card title={<span className="flex items-center gap-2">Change severity <SeverityBadge level={data.severity.level} /></span>} subtitle={`Score ${data.severity.score} — rule-based, every factor shown`}>
              <ul className="space-y-1 text-xs text-text-2">{data.severity.factors.map((f, i) => <li key={i}>+{f.weight} · {f.detail}</li>)}</ul>
            </Card>
            <Card title="Impacted obligations" subtitle="Obligations extracted from changed clauses">
              {!data.impacted_obligations.length ? <p className="text-sm text-text-3">No extracted obligations sit on changed clauses.</p> : (
                <ul className="scroll-thin max-h-56 space-y-2 overflow-y-auto text-xs">
                  {data.impacted_obligations.map((o) => (
                    <li key={o.obligation_id}>
                      <span className="font-mono text-cyan">{o.clause_ref}</span> {o.description.slice(0, 140)}…
                      {!o.is_active && <Badge className="ml-1">Superseded</Badge>}
                      {o.register_entries.map((r) => <span key={r.id} className="ml-1"><StatusBadge status={r.status} /> {r.owner}</span>)}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <Card title={`${data.from_version.label} → ${data.to_version.label}`} subtitle="Word-level diff: insertions highlighted, deletions struck through">
            {!changes.length ? <EmptyState title="No changes of this type" /> : (
              <ul className="space-y-4">
                {changes.map((c, i) => (
                  <li key={i} className="rounded-lg border border-line p-3">
                    <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
                      <Badge color={c.change_type === "added" ? "#0aac23" : c.change_type === "removed" ? "#dc3c3d" : c.change_type === "modified" ? "#fbb315" : "#94a3b8"}>{label(c.change_type)}</Badge>
                      <span className="font-mono text-text-2">{c.old_ref && c.new_ref && c.old_ref !== c.new_ref ? `${c.old_ref} → ${c.new_ref}` : c.new_ref ?? c.old_ref}</span>
                      {c.change_type === "modified" && <span className="text-text-3">similarity {c.similarity.toFixed(2)}</span>}
                      {c.signals.map((s, j) => <Badge key={j} color="#a78bfa" title={s.detail ?? [...(s.removed ?? []).map((x) => `−${x}`), ...(s.added ?? []).map((x) => `+${x}`)].join(" ")}>{label(s.type)}</Badge>)}
                    </div>
                    <p className="text-sm leading-relaxed">
                      {c.change_type === "added" ? <ins className="diff-ins">{c.new_text}</ins>
                        : c.change_type === "removed" ? <del className="diff-del">{c.old_text}</del>
                          : c.diff.length ? c.diff.map((d, j) => d.op === "equal" ? <span key={j}>{d.text} </span>
                            : d.op === "insert" ? <ins key={j} className="diff-ins">{d.text} </ins> : <del key={j} className="diff-del">{d.text} </del>)
                            : <span className="text-text-2">{c.new_text}</span>}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
      <Disclaimer>Change detection compares retrieved official texts. Severity is a transparent rule-based triage aid; confirm impact with compliance and legal review.</Disclaimer>
    </div>
  );
}

function Obligations({ regId }: { regId: number }) {
  const { data, error, isLoading } = useSWR<Obligation[]>(`/regulations/${regId}/obligations`);
  if (error) return <ErrorState error={error} />;
  if (isLoading || !data) return <Loading rows={6} />;
  return (
    <Card pad={false} title="Extracted obligations" subtitle="Rule-based extraction (modal verbs + list inheritance); confidence shown per item">
      <div className="p-3">
        <Table head={["Clause", "Obligation", "Elements", "Modality", "Confidence"]} empty={!data.length}>
          {data.map((o) => (
            <tr key={o.id}>
              <td className="whitespace-nowrap font-mono text-xs text-cyan">{o.clause_ref}</td>
              <td className="max-w-xl text-sm">{o.description}
                {(o.deadlines?.length > 0 || o.thresholds?.length > 0) && <div className="mt-1 flex flex-wrap gap-1">
                  {o.deadlines?.map((d) => <Badge key={d} color="#fbb315">{d}</Badge>)}{o.thresholds?.map((t) => <Badge key={t} color="#a78bfa">{t}</Badge>)}</div>}
              </td>
              <td className="text-xs text-text-2">{o.elements.map((e) => e.label).join(", ") || "—"}</td>
              <td className="text-xs">{o.modality}</td>
              <td className="text-xs tabular-nums">{o.confidence.toFixed(2)}</td>
            </tr>
          ))}
        </Table>
      </div>
    </Card>
  );
}
