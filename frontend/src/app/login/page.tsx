"use client";

import { BookOpenCheck, Lock, ShieldCheck } from "lucide-react";
import { motion } from "framer-motion";
import { FormEvent, useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { Button, Field, Input } from "@/components/ui";

type DemoAccounts = { accounts: { email: string; full_name: string; role: string; organization: string }[]; password_hint: string };

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: demo } = useSWR<DemoAccounts>("/auth/demo-accounts");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/login", { email, password });
      const next = new URLSearchParams(window.location.search).get("next");
      window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <div className="relative hidden overflow-hidden border-r border-line lg:block">
        <div className="absolute inset-0 bg-[radial-gradient(600px_300px_at_30%_30%,rgba(34,211,238,0.14),transparent),radial-gradient(500px_300px_at_70%_80%,rgba(167,139,250,0.12),transparent)]" />
        <div className="relative flex h-full flex-col justify-between p-12">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-cyan/30 to-violet/30 ring-1 ring-cyan/40"><BookOpenCheck className="h-5 w-5 text-cyan" /></div>
            <span className="text-lg font-semibold">FinReg AI</span>
          </div>
          <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
            <h1 className="max-w-lg text-4xl font-semibold leading-tight tracking-tight">Regulatory intelligence for India and the United States.</h1>
            <p className="mt-4 max-w-md text-text-2">Track official regulatory sources, ask cited questions, detect policy gaps, monitor obligations and score risk — with evidence and human review at every step.</p>
            <ul className="mt-8 space-y-3 text-sm text-text-2">
              {["Every answer cites the official clause it relies on", "Findings stay pending until a human reviewer decides",
                "Synthetic demo data is labelled as such throughout"].map((t) => (
                <li key={t} className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-cyan" />{t}</li>
              ))}
            </ul>
          </motion.div>
          <p className="text-xs text-text-3">Decision support only — not legal advice, regulatory approval or compliance certification.</p>
        </div>
      </div>
      <div className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm">
          <h2 className="flex items-center gap-2 text-xl font-semibold"><Lock className="h-5 w-5 text-cyan" />Sign in</h2>
          <p className="mt-1 text-sm text-text-2">Use your organisation account.</p>
          <form onSubmit={submit} className="mt-6 space-y-4">
            <Field label="Email"><Input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
            <Field label="Password"><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
            {error && <p role="alert" className="rounded-lg border border-sev-critical/40 bg-sev-critical/10 px-3 py-2 text-sm text-[#ffc2c2]">{error}</p>}
            <Button type="submit" variant="primary" className="w-full" loading={busy}>Sign in</Button>
          </form>
          {!!demo?.accounts.length && (
            <div className="mt-8">
              <p className="mb-2 text-xs font-medium uppercase tracking-wider text-text-3">Synthetic demo accounts</p>
              <div className="panel divide-y divide-line">
                {demo.accounts.map((a) => (
                  <button key={a.email} type="button" onClick={() => setEmail(a.email)} className="block w-full px-3 py-2 text-left hover:bg-ink-700/50">
                    <div className="text-sm">{a.role}</div>
                    <div className="text-xs text-text-3">{a.email} · {a.organization}</div>
                  </button>
                ))}
              </div>
              <p className="mt-2 text-xs text-text-3">{demo.password_hint}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
