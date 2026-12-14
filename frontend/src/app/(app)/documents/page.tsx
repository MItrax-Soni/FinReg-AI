"use client";

import { Download, FileText, FolderOpen, ShieldAlert, Trash2, Upload } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR from "swr";
import { EvidenceTable } from "@/components/evidence";
import { Can, useSession } from "@/components/providers";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Input, Loading, Modal, OriginBadge, PageHeader, Select, Table, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { bytes, fmtDate, label } from "@/lib/format";
import type { Evidence, PolicyDoc } from "@/lib/types";

type Detail = PolicyDoc & {
  sections: { id: number; ref: string; title: string; text: string; topics: string[] | null }[];
  controls: { id: number; code: string; description: string; control_type: string | null; owner: string | null; frequency: string | null; topics: string[] | null; extraction_method: string }[];
};

export default function DocumentsPage() {
  return <Suspense fallback={<Loading rows={8} />}><Inner /></Suspense>;
}

function Inner() {
  const sp = useSearchParams();
  const [tab, setTab] = useState<"policies" | "evidence">("policies");
  const [open, setOpen] = useState<number | null>(sp.get("doc") ? Number(sp.get("doc")) : null);
  const [uploading, setUploading] = useState(false);
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const { can } = useSession();
  const { data, error, isLoading, mutate } = useSWR<PolicyDoc[]>(`/policies?${new URLSearchParams({ ...(type && { policy_type: type }), ...(q && { q }) })}`);
  const { data: types } = useSWR<string[]>("/policies/types");
  const { data: ev, mutate: mutEv } = useSWR<Evidence[]>(can("evidence:read") ? "/evidence" : null);
  const { run, busy } = useAction();
  const del = async (d: PolicyDoc) => {
    if (!confirm(`Delete "${d.title}" (${d.filename})?`)) return;
    await run(`d${d.id}`, () => api.del(`/policies/${d.id}`), "Document deleted");
    mutate();
  };
  return (
    <div>
      <PageHeader title="Document Repository" icon={<FolderOpen className="h-5 w-5" />} subtitle="Internal policies, procedures and audit evidence. Uploaded content is treated as untrusted input."
        actions={<Can perm="policies:upload"><Button variant="primary" icon={<Upload className="h-4 w-4" />} onClick={() => setUploading(true)}>Upload policy</Button></Can>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "policies", label: "Policies & procedures", count: data?.length }, { id: "evidence", label: "Evidence", count: ev?.length }]} />
      {tab === "policies" && (
        <Card pad={false}>
          <div className="flex flex-wrap gap-2 border-b border-line p-3">
            <Input aria-label="Search documents" placeholder="Search title or filename…" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-xs" />
            <Select aria-label="Policy type" className="w-52" value={type} onChange={(e) => setType(e.target.value)} placeholder="All types" options={(types ?? []).map((t) => ({ value: t, label: label(t) }))} />
          </div>
          <div className="p-3">
            {error ? <ErrorState error={error} retry={() => mutate()} /> : isLoading || !data ? <Loading rows={6} /> : (
              <Table head={["Document", "Type", "Structure", "Extraction", "Uploaded", ""]} empty={!data.length}>
                {data.map((d) => (
                  <tr key={d.id}>
                    <td><button onClick={() => setOpen(d.id)} className="text-left font-medium hover:text-cyan">{d.title}</button>
                      <div className="flex flex-wrap items-center gap-1 text-[11px] text-text-3">{d.filename} · {bytes(d.size_bytes)} <OriginBadge origin={d.data_origin} />
                        {!!d.injection_flags?.length && <Badge color="#f18a59" title="Instruction-like text was detected and neutralised before any AI processing"><ShieldAlert className="h-3 w-3" />{d.injection_flags.length} injection pattern(s)</Badge>}</div></td>
                    <td className="text-xs">{label(d.policy_type)}<div className="text-text-3">{d.business_unit}</div></td>
                    <td className="text-xs">{d.section_count} sections · {d.control_count} controls</td>
                    <td className="text-xs">{d.extraction_method}{d.page_count ? ` · ${d.page_count} pages` : ""}{d.processing_status !== "processed" && <div><Badge color="#fbb315">{label(d.processing_status)}</Badge></div>}</td>
                    <td className="whitespace-nowrap text-xs">{fmtDate(d.created_at)}</td>
                    <td className="whitespace-nowrap">
                      <a href={api.href(`/policies/${d.id}/download`)} aria-label={`Download ${d.filename}`}><Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />} /></a>
                      {can("policies:upload") && <Button size="sm" variant="ghost" aria-label={`Delete ${d.filename}`} loading={busy === `d${d.id}`} icon={<Trash2 className="h-3.5 w-3.5" />} onClick={() => del(d)} />}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </div>
        </Card>
      )}
      {tab === "evidence" && (ev ? <EvidenceTable evidence={ev} onChange={() => mutEv()} /> : <Loading />)}
      <DocModal key={open ?? "none"} id={open} onClose={() => setOpen(null)} />
      <UploadModal open={uploading} types={types ?? []} onClose={() => setUploading(false)} onDone={() => mutate()} />
    </div>
  );
}

function DocModal({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data: d, error } = useSWR<Detail>(id ? `/policies/${id}` : null);
  const [tab, setTab] = useState<"sections" | "controls">("sections");
  return (
    <Modal open={id !== null} onClose={onClose} title={d?.title ?? "Document"} wide>
      {error ? <ErrorState error={error} /> : !d ? <Loading rows={6} /> : (
        <div className="space-y-3 text-sm">
          <p className="flex flex-wrap items-center gap-2 text-xs text-text-3">{d.filename} · {label(d.policy_type)} · checksum <span className="font-mono">{d.checksum.slice(0, 12)}</span> <OriginBadge origin={d.data_origin} /></p>
          {!!d.warnings?.length && d.warnings.map((w, i) => <p key={i} className="text-xs text-sev-medium">⚠ {w}</p>)}
          {!!d.injection_flags?.length && (
            <div className="rounded-lg border border-sev-high/40 bg-sev-high/10 p-2 text-xs text-[#ffd0b8]">
              <b>Prompt-injection screening:</b> {d.injection_flags.length} instruction-like passage(s) were neutralised and are never followed by the AI.
              <ul className="mt-1 list-disc pl-4">{d.injection_flags.slice(0, 5).map((f, i) => <li key={i}>{label(f.type)}: “{f.excerpt}”</li>)}</ul>
            </div>
          )}
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "sections", label: "Sections", count: d.sections.length }, { id: "controls", label: "Extracted controls", count: d.controls.length }]} />
          {tab === "sections" ? (
            <ol className="space-y-3">{d.sections.map((s) => (
              <li key={s.id}><div className="flex items-baseline gap-2"><span className="font-mono text-xs text-cyan">{s.ref}</span><b>{s.title}</b></div>
                <p className="mt-0.5 whitespace-pre-line text-text-2">{s.text}</p></li>
            ))}</ol>
          ) : !d.controls.length ? <EmptyState title="No controls extracted" icon={<FileText className="h-8 w-8" />} /> : (
            <Table head={["Code", "Control", "Type", "Owner", "Frequency"]}>
              {d.controls.map((c) => <tr key={c.id}><td className="font-mono text-xs">{c.code}</td><td className="max-w-md text-sm">{c.description}</td><td className="text-xs">{c.control_type ?? "—"}</td><td className="text-xs">{c.owner ?? "—"}</td><td className="text-xs">{c.frequency ?? "—"}</td></tr>)}
            </Table>
          )}
        </div>
      )}
    </Modal>
  );
}

function UploadModal({ open, types, onClose, onDone }: { open: boolean; types: string[]; onClose: () => void; onDone: () => void }) {
  const { run, busy } = useAction();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [type, setType] = useState("other");
  const [unit, setUnit] = useState("");
  const submit = async () => {
    if (!file) return;
    const fd = new FormData(); fd.append("file", file); fd.append("title", title); fd.append("policy_type", type); fd.append("business_unit", unit);
    const r = await run("u", () => api.upload<PolicyDoc>("/policies", fd));
    if (r) {
      onDone(); onClose(); setFile(null); setTitle("");
      if (r.injection_flags?.length) alert(`Uploaded. ${r.injection_flags.length} instruction-like passage(s) were detected and neutralised.`);
    }
  };
  return (
    <Modal open={open} onClose={onClose} title="Upload policy or procedure" footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!file || title.length < 2} loading={busy === "u"} onClick={submit}>Upload & extract</Button></>}>
      <div className="space-y-3">
        <Field label="File (PDF, DOCX, TXT, MD)" hint="Text is extracted, segmented into sections and screened for prompt injection."><Input type="file" accept=".pdf,.docx,.txt,.md" onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); if (f && !title) setTitle(f.name.replace(/\.[^.]+$/, "").replace(/[_-]/g, " ")); }} /></Field>
        <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Type"><Select value={type} onChange={(e) => setType(e.target.value)} options={types.map((t) => ({ value: t, label: label(t) }))} /></Field>
          <Field label="Business unit"><Input value={unit} onChange={(e) => setUnit(e.target.value)} /></Field>
        </div>
      </div>
    </Modal>
  );
}
