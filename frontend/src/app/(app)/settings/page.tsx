"use client";

import { Settings } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";
import { useJurisdiction, useSession } from "@/components/providers";
import { Badge, Button, Card, Disclaimer, Field, Input, Loading, OriginBadge, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { fmtDate } from "@/lib/format";

export default function SettingsPage() {
  const { me, can, refresh } = useSession();
  const { jurisdiction, setJurisdiction } = useJurisdiction();
  const { data: status } = useSWR<{ provider: { active: string; model: string; generative: boolean } }>(can("copilot:use") ? "/copilot/status" : null);
  const { run, busy } = useAction();
  // Unsaved edits (null = show the stored organisation settings).
  const [unitsDraft, setUnits] = useState<string | null>(null);
  const [jurisDraft, setJuris] = useState<string[] | null>(null);
  const units = unitsDraft ?? me?.organization.business_units.join(", ") ?? "";
  const juris = jurisDraft ?? me?.organization.jurisdictions ?? [];
  if (!me) return <Loading rows={6} />;
  const saveOrg = async () => {
    const r = await run("o", () => api.patch("/admin/organization", { business_units: units.split(",").map((s) => s.trim()).filter(Boolean), jurisdictions: juris }), "Organisation settings saved");
    if (r) { setUnits(null); setJuris(null); refresh(); }
  };
  return (
    <div className="max-w-4xl space-y-4">
      <PageHeader title="Settings" icon={<Settings className="h-5 w-5" />} subtitle="Profile, workspace preferences and organisation configuration" />
      <Card title="Profile">
        <dl className="grid grid-cols-[160px_1fr] gap-y-2 text-sm">
          <dt className="text-text-3">Name</dt><dd>{me.user.full_name}</dd>
          <dt className="text-text-3">Email</dt><dd>{me.user.email}</dd>
          <dt className="text-text-3">Title</dt><dd>{me.user.title || "—"}</dd>
          <dt className="text-text-3">Role</dt><dd><Badge>{me.user.role_display}</Badge></dd>
          <dt className="text-text-3">Session expires</dt><dd>{fmtDate(me.session_expires_at, true)}</dd>
          <dt className="text-text-3">Permissions</dt><dd className="flex flex-wrap gap-1">{me.user.permissions.map((p) => <span key={p} className="rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[10px] text-text-2">{p}</span>)}</dd>
        </dl>
      </Card>
      <Card title="Workspace preferences">
        <Field label="Default jurisdiction filter"><Select className="max-w-xs" value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value as "ALL" | "US" | "IN")} options={[{ value: "ALL", label: "US + India" }, { value: "US", label: "United States" }, { value: "IN", label: "India" }]} /></Field>
        <p className="mt-3 text-xs text-text-3">Copilot provider: {status ? `${status.provider.active}${status.provider.generative ? ` (${status.provider.model})` : " — extractive answers, no LLM"}` : "—"}. Provider and API keys are configured server-side via environment variables only.</p>
      </Card>
      <Card title="Organisation" subtitle={<span className="flex items-center gap-2">{me.organization.name}<OriginBadge origin={me.organization.data_origin} /></span>}>
        <fieldset disabled={!can("users:manage")} className="space-y-3">
          <Field label="Jurisdictions in scope">
            <div className="flex gap-4 text-sm">{["US", "IN"].map((j) => <label key={j} className="flex items-center gap-1.5"><input type="checkbox" className="accent-cyan" checked={juris.includes(j)} onChange={() => setJuris(juris.includes(j) ? juris.filter((x) => x !== j) : [...juris, j])} />{j === "US" ? "United States" : "India"}</label>)}</div>
          </Field>
          <Field label="Business units (comma-separated)"><Input value={units} onChange={(e) => setUnits(e.target.value)} /></Field>
          {can("users:manage") && <div className="flex justify-end"><Button variant="primary" loading={busy === "o"} onClick={saveOrg}>Save organisation settings</Button></div>}
        </fieldset>
      </Card>
      <Disclaimer>FinReg AI provides decision support. Its outputs are not legal advice, regulator approval or a compliance certification.</Disclaimer>
    </div>
  );
}
