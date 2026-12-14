"use client";

import { BadgeCheck, Download } from "lucide-react";
import { useSession } from "@/components/providers";
import { Badge, Button, Card, OriginBadge, Table } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { bytes, fmtDate, label } from "@/lib/format";
import type { Evidence } from "@/lib/types";

export function EvidenceTable({ evidence, onChange }: { evidence: Evidence[]; onChange: () => void }) {
  const { me, can } = useSession();
  const { run, busy } = useAction();
  return (
    <Card pad={false}><div className="p-3"><Table head={["File", "Description", "Linked to", "Size", "Uploaded", "Verification", ""]} empty={!evidence.length}>
      {evidence.map((e) => (
        <tr key={e.id}>
          <td className="text-sm">{e.filename}<div className="font-mono text-[10px] text-text-3">sha256 {e.checksum.slice(0, 12)}…</div></td>
          <td className="max-w-xs text-xs text-text-2">{e.description}</td>
          <td className="text-xs">{e.linked_type ? `${label(e.linked_type)} #${e.linked_id}` : "—"}</td>
          <td className="text-xs">{bytes(e.size_bytes)}</td>
          <td className="text-xs">{fmtDate(e.created_at)} <OriginBadge origin={e.data_origin} /></td>
          <td>{e.verified ? <Badge color="#0aac23">Verified</Badge> : can("audits:manage") && e.uploaded_by_id !== me?.user.id
            ? <Button size="sm" icon={<BadgeCheck className="h-3.5 w-3.5" />} loading={busy === `v${e.id}`} onClick={async () => { await run(`v${e.id}`, () => api.post(`/evidence/${e.id}/verify`), "Evidence verified"); onChange(); }}>Verify</Button>
            : <Badge color="#fbb315" title={e.uploaded_by_id === me?.user.id ? "You uploaded this — another person must verify it" : undefined}>Unverified</Badge>}</td>
          <td><a href={api.href(`/evidence/${e.id}/download`)} aria-label={`Download ${e.filename}`}><Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />}>Download</Button></a></td>
        </tr>
      ))}
    </Table></div></Card>
  );
}

