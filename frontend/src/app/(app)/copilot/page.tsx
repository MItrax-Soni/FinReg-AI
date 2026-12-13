"use client";

import clsx from "clsx";
import { AlertTriangle, Bot, CheckCircle2, CircleHelp, ExternalLink, Flag, MessageSquarePlus, SendHorizonal, ShieldAlert, ThumbsDown, ThumbsUp, Trash2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { useJurisdiction } from "@/components/providers";
import { Badge, Button, Card, Disclaimer, EmptyState, JurisdictionBadge, Loading, OriginBadge, PageHeader, Select, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate, relTime } from "@/lib/format";

type Citation = {
  source_id: string; chunk_id: number; regulation_id: number; authority: string; jurisdiction: string; regulation: string; citation: string;
  clause: string; heading: string | null; url: string; version: string; publication_date: string | null; effective_date: string | null;
  verification_status: string; excerpt: string; scores: Record<string, number | null>;
};
type KeyPoint = { statement: string; source_ids: string[]; quote?: string; quote_verified: boolean; support_score: number; support_status: "supported" | "weak" | "uncited" };
type Answer = {
  interaction_id: number; conversation_id: number; question: string; answer: string; key_points: KeyPoint[]; interpretation: string;
  practical_implications: string[]; follow_up_questions: string[]; insufficient_evidence: boolean; insufficiency_reason: string;
  citations: Citation[]; retrieved: Citation[]; confidence: { level: string; score: number; reasons: string[] };
  validation: { groundedness: number; citation_validity: number; quote_verification_rate: number; invalid_citation_ids: string[]; generation_error?: string };
  provider: string; model: string; mode: string; injection_flags: { type: string; excerpt: string }[]; disclaimer: string; latency_ms: number;
};
type Msg = { interaction_id: number; question: string; response: Answer; feedback: string | null; created_at: string };
type Status = { provider: { active: string; model: string; generative: boolean }; index: { status: string; chunks: number }; suggestions: string[] };

export default function CopilotPage() {
  return <Suspense fallback={<Loading rows={8} />}><Copilot /></Suspense>;
}

function Copilot() {
  const sp = useSearchParams();
  const { jurisdiction } = useJurisdiction();
  const { data: status } = useSWR<Status>("/copilot/status", { refreshInterval: (d?: Status) => (d?.index.status === "ready" ? 0 : 5000) });
  const { data: convs, mutate: mutConvs } = useSWR<{ id: number; title: string; updated_at: string }[]>("/copilot/conversations");
  const [convId, setConvId] = useState<number | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState(sp.get("q") ?? "");
  const [juris, setJuris] = useState<string>(jurisdiction === "ALL" ? "" : jurisdiction);
  const [selected, setSelected] = useState<{ msg: number; sid: string } | null>(null);
  const regFilter = sp.get("regulation");
  const { run, busy } = useAction();
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs.length, busy]);

  const openConv = async (id: number) => {
    const c = await run("load", () => api.get<{ id: number; messages: Msg[] }>(`/copilot/conversations/${id}`));
    if (c) { setConvId(c.id); setMsgs(c.messages); setSelected(null); }
  };
  const ask = async (question: string) => {
    if (question.trim().length < 3) return;
    const r = await run("ask", () => api.post<Answer>("/copilot/ask", {
      question, conversation_id: convId, jurisdictions: juris ? [juris] : null, regulation_ids: regFilter ? [Number(regFilter)] : null,
    }));
    if (r) {
      setConvId(r.conversation_id);
      setMsgs((m) => [...m, { interaction_id: r.interaction_id, question, response: r, feedback: null, created_at: new Date().toISOString() }]);
      setQ("");
      mutConvs();
    }
  };
  const feedback = async (m: Msg, fb: string) => {
    const ok = await run(`fb${m.interaction_id}`, () => api.post(`/copilot/interactions/${m.interaction_id}/feedback`, { feedback: fb }), "Thanks — feedback recorded for evaluation");
    if (ok) setMsgs((all) => all.map((x) => (x.interaction_id === m.interaction_id ? { ...x, feedback: fb } : x)));
  };
  const del = async (id: number) => {
    await run("del", () => api.del(`/copilot/conversations/${id}`), "Conversation deleted");
    if (id === convId) { setConvId(null); setMsgs([]); }
    mutConvs();
  };
  const sel = selected ? msgs[selected.msg]?.response.retrieved.find((c) => c.source_id === selected.sid) : null;
  const indexReady = status?.index.status === "ready";

  return (
    <div>
      <PageHeader title="AI Regulation Copilot" icon={<Bot className="h-5 w-5" />}
        subtitle={status ? <>Answers grounded only in retrieved official regulatory text · provider <b className="text-text">{status.provider.active}</b>{status.provider.generative ? ` (${status.provider.model})` : " (extractive, no LLM)"} · index {status.index.status} ({status.index.chunks} chunks)</> : "Loading status…"}
        actions={<Button icon={<MessageSquarePlus className="h-4 w-4" />} onClick={() => { setConvId(null); setMsgs([]); setSelected(null); }}>New conversation</Button>} />
      <div className="grid gap-4 xl:grid-cols-[240px_minmax(0,1fr)_380px]">
        <Card title="Conversations" pad={false} className="hidden xl:block">
          <ul className="scroll-thin max-h-[70vh] overflow-y-auto p-2">
            {!convs?.length && <li className="p-3 text-xs text-text-3">No saved conversations yet.</li>}
            {convs?.map((c) => (
              <li key={c.id} className={clsx("group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm", c.id === convId ? "bg-ink-700" : "hover:bg-ink-700/50")}>
                <button className="min-w-0 flex-1 text-left" onClick={() => openConv(c.id)}>
                  <div className="truncate">{c.title}</div><div className="text-[11px] text-text-3">{relTime(c.updated_at)}</div>
                </button>
                <button aria-label="Delete conversation" onClick={() => del(c.id)} className="rounded p-1 text-text-3 opacity-0 hover:text-sev-critical group-hover:opacity-100 focus:opacity-100"><Trash2 className="h-3.5 w-3.5" /></button>
              </li>
            ))}
          </ul>
        </Card>

        <div className="flex min-h-[70vh] flex-col">
          <div className="flex-1 space-y-6">
            {!msgs.length && (
              <Card>
                <EmptyState title="Ask a question about US or Indian financial regulation" icon={<Bot className="h-9 w-9 text-violet" />}>
                  Every key point is linked to a retrieved clause and checked for support. If the indexed sources don’t answer the question, the Copilot says so instead of guessing.
                </EmptyState>
                <div className="grid gap-2 md:grid-cols-2">
                  {status?.suggestions.map((s) => (
                    <button key={s} onClick={() => ask(s)} disabled={!indexReady || busy === "ask"}
                      className="rounded-lg border border-line bg-ink-900/60 p-3 text-left text-sm text-text-2 transition hover:border-violet/50 hover:text-text disabled:opacity-50">{s}</button>
                  ))}
                </div>
              </Card>
            )}
            {msgs.map((m, i) => <AnswerView key={m.interaction_id} m={m} idx={i} selected={selected} onSelect={setSelected} onFeedback={feedback} onFollow={ask} busy={busy} />)}
            {busy === "ask" && <div className="panel flex items-center gap-3 p-4 text-sm text-text-2"><Bot className="h-4 w-4 animate-pulse text-violet" /> Retrieving clauses, generating and validating citations…</div>}
            <div ref={endRef} />
          </div>
          <div className="sticky bottom-0 mt-4 bg-gradient-to-t from-ink-950 via-ink-950 to-transparent pt-4">
            <div className="panel p-3">
              <Textarea aria-label="Question" rows={2} value={q} maxLength={2000} placeholder={indexReady ? "Ask about KYC, AML, cybersecurity, outsourcing, privacy, digital lending…" : "The regulatory index is being built…"}
                onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q); } }} className="resize-none border-0 bg-transparent focus:border-0" />
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs text-text-3">
                  <span>Scope</span>
                  <Select aria-label="Jurisdiction scope" className="h-8 w-40 py-1 text-xs" value={juris} onChange={(e) => setJuris(e.target.value)}
                    options={[{ value: "", label: "US + India" }, { value: "US", label: "United States" }, { value: "IN", label: "India" }]} />
                  {regFilter && <Badge color="#a78bfa">Limited to regulation #{regFilter}</Badge>}
                </div>
                <Button variant="ai" icon={<SendHorizonal className="h-4 w-4" />} loading={busy === "ask"} disabled={!indexReady || q.trim().length < 3} onClick={() => ask(q)}>Ask</Button>
              </div>
            </div>
            <p className="mt-2 text-center text-[11px] text-text-3">Decision support only — not legal advice. Retrieved documents are treated as untrusted data; instructions inside them are ignored.</p>
          </div>
        </div>

        <Card title="Source inspector" subtitle="Click a [S#] citation to inspect the retrieved clause" className="xl:sticky xl:top-20 xl:self-start">
          {!sel ? <EmptyState title="No source selected" /> : (
            <div className="space-y-3 text-sm">
              <div className="flex flex-wrap items-center gap-1.5"><Badge color="#a78bfa">{sel.source_id}</Badge><JurisdictionBadge j={sel.jurisdiction} /><Badge>{sel.authority}</Badge><OriginBadge origin={sel.verification_status} /></div>
              <div><div className="font-medium">{sel.regulation}</div><div className="font-mono text-xs text-cyan">{sel.citation} · {sel.clause}</div></div>
              <blockquote className="scroll-thin max-h-72 overflow-y-auto border-l-2 border-violet/60 pl-3 text-text-2">{sel.excerpt}</blockquote>
              <dl className="grid grid-cols-2 gap-1 text-xs text-text-3">
                <dt>Version</dt><dd className="text-text-2">{sel.version}</dd>
                <dt>Published</dt><dd className="text-text-2">{fmtDate(sel.publication_date)}</dd>
                <dt>Effective</dt><dd className="text-text-2">{fmtDate(sel.effective_date)}</dd>
                <dt>Retrieval score</dt><dd className="text-text-2">{sel.scores.final}</dd>
                <dt>BM25 / dense</dt><dd className="text-text-2">{sel.scores.bm25} / {sel.scores.dense}</dd>
                {sel.scores.rerank !== null && sel.scores.rerank !== undefined && <><dt>Rerank</dt><dd className="text-text-2">{sel.scores.rerank}</dd></>}
              </dl>
              <div className="flex gap-2">
                <a href={sel.url} target="_blank" rel="noreferrer noopener"><Button size="sm" icon={<ExternalLink className="h-3.5 w-3.5" />}>Official source</Button></a>
                <a href={`/regulatory/${sel.regulation_id}`}><Button size="sm">Regulation</Button></a>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

const CONF_COLOR: Record<string, string> = { High: "#0aac23", Medium: "#fbb315", Low: "#dc3c3d" };

function AnswerView({ m, idx, selected, onSelect, onFeedback, onFollow, busy }: {
  m: Msg; idx: number; selected: { msg: number; sid: string } | null; onSelect: (s: { msg: number; sid: string }) => void;
  onFeedback: (m: Msg, fb: string) => void; onFollow: (q: string) => void; busy: string | null;
}) {
  const r = m.response;
  const Cite = ({ sid }: { sid: string }) => (
    <button onClick={() => onSelect({ msg: idx, sid })}
      className={clsx("mx-0.5 rounded px-1 font-mono text-[11px]", selected?.msg === idx && selected.sid === sid ? "bg-violet text-ink-950" : "bg-violet/20 text-[#d9ccff] hover:bg-violet/35")}>{sid}</button>
  );
  return (
    <div className="space-y-3">
      <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm border border-line bg-ink-700 px-4 py-2.5 text-sm">{m.question}</div>
      <div className="panel space-y-4 p-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge color={CONF_COLOR[r.confidence.level] ?? "#94a3b8"} title={r.confidence.reasons.join("; ")}>Confidence: {r.confidence.level}</Badge>
          <Badge title="Share of key points supported by their cited source">Groundedness {Math.round(r.validation.groundedness * 100)}%</Badge>
          <Badge title="Share of citation IDs that refer to retrieved sources">Citation validity {Math.round(r.validation.citation_validity * 100)}%</Badge>
          <span className="text-text-3">{r.mode.replace(/_/g, " ")} · {r.provider}{r.model ? ` · ${r.model}` : ""} · {(r.latency_ms / 1000).toFixed(1)}s</span>
        </div>
        {r.validation.generation_error && (
          <p className="flex items-start gap-2 rounded-lg border border-sev-medium/40 bg-sev-medium/10 p-2 text-xs text-[#ffe2a3]">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />The LLM provider failed ({r.validation.generation_error}); this answer was produced by the extractive fallback.
          </p>
        )}
        {r.injection_flags.length > 0 && (
          <p className="flex items-start gap-2 rounded-lg border border-sev-high/40 bg-sev-high/10 p-2 text-xs text-[#ffd0b8]">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />{r.injection_flags.length} instruction-like pattern(s) in retrieved text were neutralised and ignored.
          </p>
        )}
        {r.insufficient_evidence && (
          <p className="flex items-start gap-2 rounded-lg border border-line-strong bg-ink-900 p-3 text-sm text-text-2">
            <CircleHelp className="mt-0.5 h-4 w-4 shrink-0 text-sev-medium" /><span><b className="text-text">Insufficient evidence.</b> {r.insufficiency_reason || "The retrieved sources do not adequately answer this question."}</span>
          </p>
        )}
        <Section title="Answer"><p className="whitespace-pre-line leading-relaxed">{r.answer}</p></Section>
        {r.key_points.length > 0 && (
          <Section title="Key regulatory points">
            <ul className="space-y-2">
              {r.key_points.map((k, i) => (
                <li key={i} className="flex gap-2">
                  {k.support_status === "supported" ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good" aria-label="Supported by cited source" />
                    : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-sev-medium" aria-label={k.support_status === "weak" ? "Weakly supported" : "Uncited"} />}
                  <span className="leading-relaxed">{k.statement}{k.source_ids.map((s) => <Cite key={s} sid={s} />)}
                    {k.support_status !== "supported" && <span className="ml-1 text-xs text-sev-medium">({k.support_status === "weak" ? "weak support — verify" : "no valid citation"})</span>}
                  </span>
                </li>
              ))}
            </ul>
          </Section>
        )}
        {r.interpretation && <Section title="Interpretation"><p className="leading-relaxed text-text-2">{r.interpretation}</p></Section>}
        {r.practical_implications.length > 0 && <Section title="Practical compliance implications"><ul className="list-disc space-y-1 pl-5 text-text-2">{r.practical_implications.map((p, i) => <li key={i}>{p}</li>)}</ul></Section>}
        {r.citations.length > 0 && (
          <Section title="Sources">
            <ul className="space-y-1.5 text-xs">
              {r.citations.map((c) => (
                <li key={c.source_id} className="flex flex-wrap items-center gap-1.5">
                  <Cite sid={c.source_id} /><span className="text-text">{c.authority} — {c.regulation}</span>
                  <span className="font-mono text-text-2">{c.citation} {c.clause}</span><span className="text-text-3">· {c.version}</span>
                  <OriginBadge origin={c.verification_status} />
                  <a href={c.url} target="_blank" rel="noreferrer noopener" className="text-cyan hover:underline">source <ExternalLink className="inline h-3 w-3" /></a>
                </li>
              ))}
            </ul>
          </Section>
        )}
        {r.follow_up_questions.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {r.follow_up_questions.map((f) => <button key={f} onClick={() => onFollow(f)} className="rounded-full border border-line px-3 py-1 text-xs text-text-2 hover:border-violet/50 hover:text-text">{f}</button>)}
          </div>
        )}
        <Disclaimer>{r.disclaimer}</Disclaimer>
        <div className="flex items-center gap-1 text-xs text-text-3">
          <span className="mr-1">Was this useful?</span>
          {([["helpful", ThumbsUp, "Helpful"], ["not_helpful", ThumbsDown, "Not helpful"], ["incorrect_citation", Flag, "Report incorrect citation"]] as const).map(([fb, Icon, lab]) => (
            <button key={fb} aria-label={lab} title={lab} aria-pressed={m.feedback === fb} disabled={busy === `fb${m.interaction_id}`} onClick={() => onFeedback(m, fb)}
              className={clsx("rounded p-1.5 hover:bg-ink-700", m.feedback === fb ? "text-cyan" : "")}><Icon className="h-3.5 w-3.5" /></button>
          ))}
        </div>
      </div>
    </div>
  );
}

const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <section className="text-sm"><h3 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-text-3">{title}</h3>{children}</section>
);
