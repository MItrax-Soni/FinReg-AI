"use client";

import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, AlertTriangle, Info, X } from "lucide-react";
import { createContext, ReactNode, useCallback, useContext, useMemo, useState } from "react";
import useSWR, { SWRConfig } from "swr";
import { fetcher } from "@/lib/api";

// ------------------------------------------------------------------ toasts
type Toast = { id: number; kind: "success" | "error" | "info"; text: string };
const ToastCtx = createContext<(kind: Toast["kind"], text: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

function ToastHost({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: number) => void }) {
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-96 max-w-[calc(100vw-2rem)] flex-col gap-2" aria-live="polite">
      <AnimatePresence>
        {toasts.map((t) => (
          <motion.div key={t.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 30 }}
            className="panel pointer-events-auto flex items-start gap-2 px-3 py-2.5 text-sm" role={t.kind === "error" ? "alert" : "status"}>
            {t.kind === "success" ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good" /> : t.kind === "error"
              ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-sev-critical" /> : <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan" />}
            <span className="flex-1">{t.text}</span>
            <button onClick={() => dismiss(t.id)} aria-label="Dismiss" className="text-text-3 hover:text-text"><X className="h-4 w-4" /></button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

// ------------------------------------------------------------------ session / auth
export type Me = {
  user: { id: number; email: string; full_name: string; title: string; role: string; role_display: string; permissions: string[] };
  organization: { id: number; name: string; jurisdictions: string[]; business_units: string[]; data_origin: string };
  session_expires_at: string;
};
type Session = { me?: Me; loading: boolean; can: (p: string) => boolean; refresh: () => void };
const SessionCtx = createContext<Session>({ loading: true, can: () => false, refresh: () => {} });
export const useSession = () => useContext(SessionCtx);

export function SessionProvider({ children }: { children: ReactNode }) {
  const { data, isLoading, mutate } = useSWR<Me>("/auth/me", fetcher, { shouldRetryOnError: false, revalidateOnFocus: false });
  const value = useMemo<Session>(() => ({
    me: data, loading: isLoading, refresh: () => mutate(),
    can: (p: string) => !!data?.user.permissions.includes(p),
  }), [data, isLoading, mutate]);
  return <SessionCtx.Provider value={value}>{children}</SessionCtx.Provider>;
}

export function Can({ perm, children, fallback = null }: { perm: string; children: ReactNode; fallback?: ReactNode }) {
  const { can } = useSession();
  return <>{can(perm) ? children : fallback}</>;
}

// ------------------------------------------------------------------ jurisdiction filter (global)
type Juris = "ALL" | "US" | "IN";
const JurCtx = createContext<{ jurisdiction: Juris; setJurisdiction: (j: Juris) => void }>({ jurisdiction: "ALL", setJurisdiction: () => {} });
export const useJurisdiction = () => useContext(JurCtx);

export function Providers({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [jurisdiction, setJurisdiction] = useState<Juris>("ALL");
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, kind, text }]);
    setTimeout(() => dismiss(id), kind === "error" ? 8000 : 4500);
  }, [dismiss]);
  return (
    <SWRConfig value={{ fetcher, revalidateOnFocus: false, shouldRetryOnError: false }}>
      <ToastCtx.Provider value={push}>
        <JurCtx.Provider value={{ jurisdiction, setJurisdiction }}>{children}</JurCtx.Provider>
        <ToastHost toasts={toasts} dismiss={dismiss} />
      </ToastCtx.Provider>
    </SWRConfig>
  );
}
