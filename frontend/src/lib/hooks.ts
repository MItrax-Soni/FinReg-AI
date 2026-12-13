"use client";

import { useCallback, useState } from "react";
import { useToast } from "@/components/providers";

/** Runs a mutation with a busy flag and success/error toasts. Errors are surfaced, never swallowed silently. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>, ok?: string): Promise<T | undefined> => {
    setBusy(key);
    try {
      const r = await fn();
      if (ok) toast("success", ok);
      return r;
    } catch (e) {
      toast("error", e instanceof Error ? e.message : "Action failed");
      return undefined;
    } finally {
      setBusy(null);
    }
  }, [toast]);
  return { busy, run };
}

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number; pages: number };
