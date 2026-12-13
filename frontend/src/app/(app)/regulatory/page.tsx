"use client";

import { ChevronDown, ChevronRight, ExternalLink, FileUp, MessageSquareText, Radar, RefreshCw, RotateCcw, Search } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import useSWR from "swr";
import { CategoryBars, JurisdictionBars } from "@/components/charts";
import { Can, useJurisdiction, useSession } from "@/components/providers";
import {
  Badge, Button, Card, Disclaimer, EmptyState, ErrorState, Field, Input, JurisdictionBadge, Loading, Modal, OriginBadge,
  PageHeader, Pager, Select, SeverityBadge, Table, Tabs,
} from "@/components/ui";
import { api, qs } from "@/lib/api";
import { Paged, useAction } from "@/lib/hooks";
import { fmtDate, label, relTime, SERIES, SEV_COLOR, SEVERITY_ORDER } from "@/lib/format";
import type { IndexStatus, Job, Regulation, Source, Update } from "@/lib/types";

type Tab = "feed" | "library" | "sources";

export default function RegulatoryPage() {
  return <Suspense fallback={<Loading rows={8} />}><RegulatoryInner /></Suspense>;
}

function RegulatoryInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as Tab) || "feed";
  const [uploadOpen, setUploadOpen] = useState(false);
  return (
    <div>
      <PageHeader title="Regulatory Intelligence" icon={<Radar className="h-5 w-5" />}
        subtitle="Official-source regulatory updates, versioned regulation texts and ingestion health (US & India)"
        actions={<Can perm="regulations:ingest"><Button icon={<FileUp className="h-4 w-4" />} onClick={() => setUploadOpen(true)}>Upload regulatory document</Button></Can>} />
      <Tabs<Tab> value={tab} onChange={(t) => router.replace(`/regulatory?tab=${t}`)}
        tabs={[{ id: "feed", label: "Update feed" }, { id: "library", label: "Regulation library" }, { id: "sources", label: "Sources & ingestion" }]} />
      {tab === "feed" && <Feed initialUpdate={sp.get("update")} />}
      {tab === "library" && <Library />}
      {tab === "sources" && <Sources />}
      <UploadModal open={uploadOpen} onClose={() => setUploadOpen(false)} />
    </div>
  );
}

// ---------------------------------------------------------------- feed
function Feed({ initialUpdate }: { initialUpdate: string | null }) {
  const { jurisdiction } = useJurisdiction();
  const [f, setF] = useState({ q: "", authority: "", severity: "", doc_type: "", sort: "date", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const [qInput, setQInput] = useState("");
  const [open, setOpen] = useState<number | null>(initialUpdate ? Number(initialUpdate) : null);
  useEffect(() => { const t = setTimeout(() => { setF((x) => ({ ...x, q: qInput })); setPage(1); }, 350); return () => clearTimeout(t); }, [qInput]);
  const juris = jurisdiction === "ALL" ? "" : jurisdiction;
  const { data, error, isLoading, mutate } = useSWR<Paged<Update>>(`/updates${qs({ ...f, jurisdiction: juris, page, page_size: 20 })}`);
  const { data: stats } = useSWR<{ total: number; by_authority: Record<string, number>; by_severity: Record<string, number>; timeline: Record<string, string | number>[]; doc_types: string[] }>("/updates/stats?days=90");
  const { data: auths } = useSWR<{ code: string; name: string; jurisdiction: string }[]>("/authorities");
  const { data: single } = useSWR<Update>(initialUpdate ? `/updates/${initialUpdate}` : null);
  const set = (k: keyof typeof f, v: string) => { setF((x) => ({ ...x, [k]: v })); setPage(1); };
  const items = data?.items ?? [];
  const shown = single && !items.some((u) => u.id === single.id) && page === 1 ? [single, ...items] : items;

  return (
    <div className="space-y-4">
      {stats && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card title="Updates by week and jurisdiction" subtitle={`Last 90 days · ${stats.total} documents from official feeds`} className="lg:col-span-2">
            {stats.timeline.length
              ? <JurisdictionBars height={190} data={stats.timeline.map((w) => ({ ...w, label: String(w.week).slice(5) }))}
                keys={[{ key: "US", name: "United States", color: SERIES.US }, { key: "IN", name: "India", color: SERIES.IN }]} />
              : <EmptyState title="No updates in the last 90 days" />}
          </Card>
          <Card title="By severity (90 days)" subtitle="Transparent rule-based classification">
            <CategoryBars height={190} colors={SEV_COLOR}
              data={SEVERITY_ORDER.filter((s) => stats.by_severity[s]).map((s) => ({ name: s, value: stats.by_severity[s] }))} />
          </Card>
        </div>
      )}
      <Card pad={false}>
        <div className="flex flex-wrap items-end gap-2 border-b border-line p-3">
          <div className="relative min-w-56 flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-text-3" aria-hidden />
            <Input aria-label="Search updates" placeholder="Search titles and abstracts…" value={qInput} onChange={(e) => setQInput(e.target.value)} className="pl-8" />
          </div>
          <Select aria-label="Authority" className="w-36" value={f.authority} onChange={(e) => set("authority", e.target.value)} placeholder="All authorities"
            options={(auths ?? []).filter((a) => !juris || a.jurisdiction === juris).map((a) => ({ value: a.code, label: a.code }))} />
          <Select aria-label="Severity" className="w-36" value={f.severity} onChange={(e) => set("severity", e.target.value)} placeholder="Any severity" options={[...SEVERITY_ORDER]} />
          <Select aria-label="Document type" className="w-44" value={f.doc_type} onChange={(e) => set("doc_type", e.target.value)} placeholder="Any type" options={stats?.doc_types ?? []} />
          <Input aria-label="From date" type="date" className="w-40" value={f.date_from} onChange={(e) => set("date_from", e.target.value)} />
          <Input aria-label="To date" type="date" className="w-40" value={f.date_to} onChange={(e) => set("date_to", e.target.value)} />
          <Select aria-label="Sort" className="w-36" value={f.sort} onChange={(e) => set("sort", e.target.value)} options={[{ value: "date", label: "Newest first" }, { value: "severity", label: "Highest severity" }]} />
        </div>
        <div className="p-3">
          {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading ? <Loading rows={6} /> : !shown.length
            ? <EmptyState title="No updates match these filters">Try widening the date range or clearing filters. Feeds only contain documents actually retrieved from official sources.</EmptyState>
            : (
              <ul className="divide-y divide-line/60">
                {shown.map((u) => <UpdateRow key={u.id} u={u} open={open === u.id} toggle={() => setOpen(open === u.id ? null : u.id)} />)}
              </ul>
            )}
          {data && <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
        </div>
      </Card>
    </div>
  );
}

function UpdateRow({ u, open, toggle }: { u: Update; open: boolean; toggle: () => void }) {
  const { run, busy } = useAction();
  const { can } = useSession();
  return (
    <li className="py-3">
      <div className="flex gap-2">
        <button onClick={toggle} aria-expanded={open} aria-label={open ? "Collapse" : "Expand"} className="mt-0.5 h-6 w-6 shrink-0 rounded text-text-3 hover:bg-ink-700 hover:text-text">
          {open ? <ChevronDown className="mx-auto h-4 w-4" /> : <ChevronRight className="mx-auto h-4 w-4" />}
        </button>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <SeverityBadge level={u.severity} /><JurisdictionBadge j={u.jurisdiction} /><Badge>{u.authority}</Badge><Badge>{u.doc_type}</Badge>
            <span className="text-text-3">Published {fmtDate(u.publication_date)}</span>
            {u.effective_date && <span className="text-text-3">· Effective {fmtDate(u.effective_date)}</span>}
          </div>
          <button onClick={toggle} className="mt-1 text-left text-sm font-medium hover:text-cyan">{u.title}</button>
          {(u.topics?.length ?? 0) > 0 && <div className="mt-1 flex flex-wrap gap-1">{u.topics.slice(0, 4).map((t) => <span key={t} className="text-[11px] text-text-3">#{t}</span>)}</div>}
          {open && (
            <div className="mt-3 space-y-3 rounded-lg border border-line bg-ink-900/50 p-3 text-sm">
              {u.abstract ? <p className="leading-relaxed text-text-2">{u.abstract}</p> : <p className="text-text-3">No abstract provided by the source.</p>}
              <div>
                <h4 className="mb-1 text-xs font-medium uppercase tracking-wider text-text-3">Why severity is {u.severity} (score {u.severity_score})</h4>
                <ul className="space-y-0.5 text-xs text-text-2">
                  {(u.severity_factors ?? []).map((f, i) => <li key={i}>+{f.weight} · {f.detail}</li>)}
                  {!u.severity_factors?.length && <li>No contributing factors recorded.</li>}
                </ul>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-text-3">
                <OriginBadge origin={u.verification_status} /><span>via {label(u.ingestion_method)}</span>
                <span>· retrieved {relTime(u.retrieved_at)}</span><span>· ID {u.external_id}</span>
              </div>
              <div className="flex flex-wrap gap-2">
                <a href={u.url} target="_blank" rel="noreferrer noopener"><Button size="sm" icon={<ExternalLink className="h-3.5 w-3.5" />}>Official source</Button></a>
                {u.regulation_id && <Link href={`/regulatory/${u.regulation_id}`}><Button size="sm">Open regulation</Button></Link>}
                <Link href={`/copilot?q=${encodeURIComponent(`What does "${u.title.slice(0, 120)}" change and who does it affect?`)}`}>
                  <Button size="sm" variant="ai" icon={<MessageSquareText className="h-3.5 w-3.5" />}>Ask Copilot</Button>
                </Link>
                {can("remediation:manage") && (
                  <Button size="sm" variant="primary" loading={busy === "task"}
                    onClick={() => run("task", () => api.post(`/updates/${u.id}/review-task`, { due_in_days: u.severity === "Critical" ? 7 : 14 }), "Impact review task created and assigned to you")}>
                    Create impact review task
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </li>
  );
}

// ---------------------------------------------------------------- library
function Library() {
  const { jurisdiction } = useJurisdiction();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [verification, setVerification] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => { setQuery(q); setPage(1); }, 350); return () => clearTimeout(t); }, [q]);
  const { data, error, isLoading, mutate } = useSWR<Paged<Regulation>>(`/regulations${qs({ q: query, jurisdiction: jurisdiction === "ALL" ? "" : jurisdiction, verification, page, page_size: 25 })}`);
  return (
    <Card pad={false}>
      <div className="flex flex-wrap gap-2 border-b border-line p-3">
        <Input aria-label="Search regulations" placeholder="Search title, citation or summary…" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-md" />
        <Select aria-label="Verification" className="w-56" value={verification} onChange={(e) => { setVerification(e.target.value); setPage(1); }} placeholder="Any verification status"
          options={["verified_official_source", "verified_by_administrator", "unverified_manual_upload"].map((v) => ({ value: v, label: label(v) }))} />
      </div>
      <div className="p-3">
        {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={8} /> : (
          <>
            <Table head={["Citation", "Title", "Authority", "Category", "Last updated", "Provenance"]} empty={!data.items.length}>
              {data.items.map((r) => (
                <tr key={r.id}>
                  <td className="whitespace-nowrap font-mono text-xs"><Link className="text-cyan hover:underline" href={`/regulatory/${r.id}`}>{r.citation}</Link></td>
                  <td className="max-w-md"><Link href={`/regulatory/${r.id}`} className="hover:text-cyan">{r.title}</Link></td>
                  <td><div className="flex items-center gap-1"><JurisdictionBadge j={r.jurisdiction} /><Badge>{r.authority}</Badge></div></td>
                  <td className="text-text-2">{label(r.category)}</td>
                  <td className="whitespace-nowrap text-text-2">{fmtDate(r.last_updated_date)}</td>
                  <td><OriginBadge origin={r.verification_status} /></td>
                </tr>
              ))}
            </Table>
            <Pager page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- sources & ingestion
function Sources() {
  const { data, error, isLoading, mutate } = useSWR<{ sources: Source[]; index: IndexStatus }>("/ingestion/sources", { refreshInterval: 10000 });
  const [jobPage, setJobPage] = useState(1);
  const { data: jobs, mutate: mutJobs } = useSWR<Paged<Job>>(`/ingestion/jobs?page=${jobPage}&page_size=15`, { refreshInterval: 10000 });
  const { run, busy } = useAction();
  const { can } = useSession();
  if (error) return <ErrorState error={error} retry={() => mutate()} />;
  if (isLoading || !data) return <Loading rows={8} />;
  const sync = async (code: string) => { await run(code, () => api.post(`/ingestion/sources/${code}/sync`), `Sync started for ${code}`); mutate(); mutJobs(); };
  const ix = data.index;
  return (
    <div className="space-y-4">
      <Card title="Retrieval index" subtitle="Hybrid BM25 + dense embeddings over regulation clauses (used by the Copilot)">
        <div className="flex flex-wrap gap-4 text-sm">
          <span>Status: <Badge color={ix.status === "ready" ? "#0aac23" : ix.status === "failed" ? "#dc3c3d" : "#fbb315"}>{label(ix.status)}</Badge></span>
          <span className="text-text-2">{ix.chunks} chunks</span>
          <span className="text-text-2">Vector backend: {ix.vector_backend ?? "—"}</span>
          <span className="text-text-2">Built {relTime(ix.built_at)}{ix.duration_s ? ` in ${ix.duration_s}s` : ""}</span>
          {ix.error && <span className="text-[#ff9c9c]">Error: {ix.error}</span>}
        </div>
      </Card>
      <Card title="Regulatory sources" subtitle="Automated sources use official APIs/RSS only; sources without permitted automated access are manual-upload" pad={false}>
        <div className="p-3">
          <Table head={["Source", "Method", "Last success", "Next sync", "Status", ""]}>
            {data.sources.map((s) => (
              <tr key={s.code}>
                <td><div className="font-medium">{s.name}</div><div className="flex items-center gap-1 text-xs text-text-3"><JurisdictionBadge j={s.jurisdiction} /> {s.code}</div></td>
                <td className="text-xs text-text-2">{label(s.ingestion_method)}{!s.automated && <div className="mt-0.5 max-w-64 text-text-3">{s.access_notes}</div>}</td>
                <td className="whitespace-nowrap text-xs" title={s.last_success_at ?? ""}>{s.automated ? relTime(s.last_success_at) : "—"}</td>
                <td className="whitespace-nowrap text-xs">{s.automated && s.next_sync_at ? fmtDate(s.next_sync_at, true) : "—"}</td>
                <td className="text-xs">
                  {s.sync_running ? <Badge color="#22d3ee">Running</Badge> : s.last_status ? <Badge color={s.last_status === "success" ? "#0aac23" : s.last_status === "failed" ? "#dc3c3d" : "#fbb315"}>{label(s.last_status)}</Badge> : <span className="text-text-3">Never run</span>}
                  {s.consecutive_failures > 0 && <div className="mt-1 text-[#ff9c9c]">{s.consecutive_failures} consecutive failure(s)</div>}
                  {s.last_error && <div className="mt-1 max-w-72 break-words text-[#ff9c9c]" title={s.last_error}>{s.last_error.slice(0, 160)}</div>}
                </td>
                <td className="text-right">
                  {s.automated && can("regulations:ingest") && (
                    <Button size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === s.code || s.sync_running} onClick={() => sync(s.code)}>Sync now</Button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        </div>
      </Card>
      <Card title="Ingestion jobs" subtitle="Every attempt is logged — failures are shown, never hidden" pad={false}>
        <div className="p-3">
          {!jobs ? <Loading /> : (
            <>
              <Table head={["Started", "Source", "Trigger", "Status", "Found / new", "Error", ""]} empty={!jobs.items.length}>
                {jobs.items.map((j) => (
                  <tr key={j.id}>
                    <td className="whitespace-nowrap text-xs">{fmtDate(j.started_at, true)}</td>
                    <td className="text-xs">{j.source ?? "—"}</td>
                    <td className="text-xs text-text-2">{j.trigger}</td>
                    <td><Badge color={j.status === "success" ? "#0aac23" : j.status === "failed" ? "#dc3c3d" : "#22d3ee"}>{label(j.status)}</Badge></td>
                    <td className="text-xs tabular-nums">{j.items_found} / {j.items_new}</td>
                    <td className="max-w-80 break-words text-xs text-[#ff9c9c]">{j.error?.slice(0, 200)}</td>
                    <td>{j.status === "failed" && can("regulations:ingest") && (
                      <Button size="sm" variant="ghost" icon={<RotateCcw className="h-3.5 w-3.5" />} loading={busy === `job${j.id}`}
                        onClick={async () => { await run(`job${j.id}`, () => api.post(`/ingestion/jobs/${j.id}/retry`), "Retry started"); mutJobs(); }}>Retry</Button>
                    )}</td>
                  </tr>
                ))}
              </Table>
              <Pager page={jobs.page} pages={jobs.pages} total={jobs.total} onPage={setJobPage} />
            </>
          )}
        </div>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- manual upload
function UploadModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { data: auths } = useSWR<{ code: string; name: string; jurisdiction: string }[]>(open ? "/authorities" : null);
  const { data: tax } = useSWR<{ topics: { code: string; label: string }[] }>(open ? "/taxonomy/topics" : null);
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({ title: "", authority: "", category: "", citation: "", document_url: "", publication_date: "", effective_date: "" });
  const { run, busy } = useAction();
  const submit = async () => {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(form).forEach(([k, v]) => v && fd.append(k, v));
    const r = await run("up", () => api.upload<Regulation>("/ingestion/upload", fd), "Uploaded — marked as an unverified manual upload until an administrator verifies it");
    if (r) { onClose(); router.push(`/regulatory/${r.id}`); }
  };
  const valid = file && form.title && form.authority && form.category;
  return (
    <Modal open={open} onClose={onClose} title="Upload regulatory document" wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!valid} loading={busy === "up"} onClick={submit}>Upload & process</Button></>}>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="md:col-span-2">
          <Field label="File (PDF, DOCX, TXT, HTML, MD)" hint="Use for sources without permitted automated access (e.g. RBI/SEBI master directions). Content is treated as untrusted input.">
            <Input type="file" accept=".pdf,.docx,.txt,.html,.htm,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Field>
        </div>
        <div className="md:col-span-2"><Field label="Title"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field></div>
        <Field label="Authority"><Select value={form.authority} onChange={(e) => setForm({ ...form, authority: e.target.value })} placeholder="Select…"
          options={(auths ?? []).map((a) => ({ value: a.code, label: `${a.code} — ${a.name}` }))} /></Field>
        <Field label="Category"><Select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} placeholder="Select…"
          options={(tax?.topics ?? []).map((t) => ({ value: t.code, label: t.label }))} /></Field>
        <Field label="Citation (optional)"><Input value={form.citation} onChange={(e) => setForm({ ...form, citation: e.target.value })} /></Field>
        <Field label="Official URL (optional)"><Input type="url" value={form.document_url} onChange={(e) => setForm({ ...form, document_url: e.target.value })} /></Field>
        <Field label="Publication date"><Input type="date" value={form.publication_date} onChange={(e) => setForm({ ...form, publication_date: e.target.value })} /></Field>
        <Field label="Effective date"><Input type="date" value={form.effective_date} onChange={(e) => setForm({ ...form, effective_date: e.target.value })} /></Field>
      </div>
      <div className="mt-3"><Disclaimer>Manual uploads are labelled “Unverified manual upload” everywhere (including Copilot citations) until an administrator attests they match the official source.</Disclaimer></div>
    </Modal>
  );
}
