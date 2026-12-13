"use client";

import clsx from "clsx";
import {
  Activity, Bell, BookOpenCheck, Bot, Building2, ChevronDown, ClipboardCheck, FileStack, FlaskConical, Gauge,
  LineChart, ListChecks, LogOut, Search, Settings, ShieldAlert, ShieldCheck, Sparkles, Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { relTime } from "@/lib/format";
import { useJurisdiction, useSession, useToast } from "./providers";
import { Badge, Loading } from "./ui";

const NAV: { href: string; label: string; icon: ReactNode; perm?: string }[] = [
  { href: "/", label: "Command Center", icon: <Gauge className="h-4 w-4" /> },
  { href: "/regulatory", label: "Regulatory Intelligence", icon: <Activity className="h-4 w-4" />, perm: "regulations:read" },
  { href: "/copilot", label: "AI Regulation Copilot", icon: <Bot className="h-4 w-4" />, perm: "copilot:use" },
  { href: "/assessments", label: "Compliance Assessment", icon: <ShieldCheck className="h-4 w-4" />, perm: "assessments:read" },
  { href: "/obligations", label: "Obligations & Monitoring", icon: <ListChecks className="h-4 w-4" />, perm: "obligations:read" },
  { href: "/risk", label: "Risk Intelligence", icon: <ShieldAlert className="h-4 w-4" />, perm: "risks:read" },
  { href: "/audits", label: "Audit Center", icon: <ClipboardCheck className="h-4 w-4" />, perm: "audits:read" },
  { href: "/documents", label: "Document Repository", icon: <FileStack className="h-4 w-4" />, perm: "policies:read" },
  { href: "/analytics", label: "Analytics & Reports", icon: <LineChart className="h-4 w-4" /> },
  { href: "/admin", label: "Administration", icon: <Users className="h-4 w-4" />, perm: "system:read" },
  { href: "/settings", label: "Settings", icon: <Settings className="h-4 w-4" /> },
];

function Sidebar() {
  const path = usePathname();
  const { can } = useSession();
  return (
    <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-line bg-ink-900/80 backdrop-blur lg:flex">
      <Link href="/" className="flex items-center gap-2.5 px-5 py-5">
        <div className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-cyan/30 to-violet/30 ring-1 ring-cyan/40">
          <BookOpenCheck className="h-5 w-5 text-cyan" />
        </div>
        <div>
          <div className="text-sm font-semibold tracking-wide">FinReg AI</div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-text-3">Regulatory Intelligence</div>
        </div>
      </Link>
      <nav className="scroll-thin flex-1 space-y-0.5 overflow-y-auto px-3 pb-4" aria-label="Main">
        {NAV.filter((n) => !n.perm || can(n.perm)).map((n) => {
          const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
          return (
            <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
              className={clsx("relative flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition",
                active ? "bg-ink-700 text-text" : "text-text-2 hover:bg-ink-800 hover:text-text")}>
              {active && <span className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded bg-cyan" />}
              <span className={active ? "text-cyan" : "text-text-3"}>{n.icon}</span>{n.label}
            </Link>
          );
        })}
      </nav>
      <div className="border-t border-line px-5 py-3 text-[10px] leading-relaxed text-text-3">
        Decision support only. Not legal advice or regulatory approval.
      </div>
    </aside>
  );
}

type SearchResult = { type: string; id: number; title: string; subtitle: string; href: string };

function GlobalSearch() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const ref = useRef<HTMLInputElement>(null);
  const { data, isLoading } = useSWR<{ results: SearchResult[] }>(q.trim().length >= 2 ? `/search?q=${encodeURIComponent(q.trim())}` : null);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);
  return (
    <div className="relative w-full max-w-md">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-3" aria-hidden />
      <input ref={ref} value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)} aria-label="Search regulations, obligations, policies and risks"
        placeholder="Search regulations, obligations, policies…  ( / )"
        className="h-9 w-full rounded-lg border border-line bg-ink-900 pl-9 pr-3 text-sm placeholder:text-text-3 focus:border-cyan focus:outline-none" />
      {open && q.trim().length >= 2 && (
        <div className="panel absolute z-40 mt-1 max-h-96 w-full overflow-y-auto p-1">
          {isLoading ? <div className="p-2"><Loading rows={2} /></div> : data?.results.length ? data.results.map((r) => (
            <button key={`${r.type}-${r.id}`} onMouseDown={() => { router.push(r.href); setOpen(false); }}
              className="block w-full rounded-md px-3 py-2 text-left hover:bg-ink-700">
              <div className="flex items-center gap-2"><Badge>{r.type}</Badge><span className="truncate text-sm">{r.title}</span></div>
              <div className="mt-0.5 truncate text-xs text-text-3">{r.subtitle}</div>
            </button>
          )) : <p className="px-3 py-2 text-sm text-text-3">No matches.</p>}
        </div>
      )}
    </div>
  );
}

type Notif = { id: number; type: string; severity: string; title: string; body: string; link?: string; read: boolean; created_at: string };

function Notifications() {
  const [open, setOpen] = useState(false);
  const { data, mutate } = useSWR<{ items: Notif[]; unread: number }>("/notifications?limit=30", { refreshInterval: 60000 });
  const router = useRouter();
  const toast = useToast();
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-label={`Notifications (${data?.unread ?? 0} unread)`} aria-expanded={open}
        className="relative grid h-9 w-9 place-items-center rounded-lg border border-line bg-ink-900 text-text-2 hover:text-text">
        <Bell className="h-4 w-4" />
        {!!data?.unread && <span className="absolute -right-1 -top-1 min-w-5 rounded-full bg-sev-critical px-1 text-center text-[10px] font-semibold leading-5 text-white">{data.unread > 99 ? "99+" : data.unread}</span>}
      </button>
      {open && (
        <div className="panel absolute right-0 z-40 mt-2 w-[26rem] max-w-[calc(100vw-2rem)]">
          <div className="flex items-center justify-between border-b border-line px-3 py-2">
            <span className="text-sm font-semibold">Notifications</span>
            <button className="text-xs text-cyan hover:underline" onClick={async () => {
              try { await api.post("/notifications/read-all"); mutate(); } catch (e) { toast("error", (e as Error).message); }
            }}>Mark all read</button>
          </div>
          <div className="scroll-thin max-h-[26rem] overflow-y-auto">
            {!data?.items.length ? <p className="p-4 text-sm text-text-3">No notifications.</p> : data.items.map((n) => (
              <button key={n.id} onClick={async () => {
                if (!n.read) { await api.post(`/notifications/${n.id}/read`).catch(() => {}); mutate(); }
                if (n.link) { router.push(n.link); setOpen(false); }
              }} className={clsx("block w-full border-b border-line/60 px-3 py-2.5 text-left hover:bg-ink-700/50", !n.read && "bg-cyan/5")}>
                <div className="flex items-start gap-2">
                  {!n.read && <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-cyan" aria-label="unread" />}
                  <div className="min-w-0">
                    <div className="text-sm leading-snug">{n.title}</div>
                    {n.body && <div className="mt-0.5 line-clamp-2 text-xs text-text-3">{n.body}</div>}
                    <div className="mt-1 text-[11px] text-text-3">{n.type} · {relTime(n.created_at)}</div>
                  </div>
                </div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ProfileMenu() {
  const { me } = useSession();
  const [open, setOpen] = useState(false);
  const router = useRouter();
  if (!me) return null;
  const initials = me.user.full_name.split(" ").map((p) => p[0]).slice(0, 2).join("");
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex items-center gap-2 rounded-lg border border-line bg-ink-900 py-1 pl-1 pr-2 hover:bg-ink-800">
        <span className="grid h-7 w-7 place-items-center rounded-md bg-violet/25 text-xs font-semibold text-[#d9ccff]">{initials}</span>
        <span className="hidden text-left md:block">
          <span className="block text-xs font-medium leading-tight">{me.user.full_name}</span>
          <span className="block text-[10px] leading-tight text-text-3">{me.user.role_display}</span>
        </span>
        <ChevronDown className="h-3.5 w-3.5 text-text-3" />
      </button>
      {open && (
        <div className="panel absolute right-0 z-40 mt-2 w-64 p-1">
          <div className="px-3 py-2 text-xs text-text-3">{me.user.email}</div>
          <Link href="/settings" onClick={() => setOpen(false)} className="flex items-center gap-2 rounded-md px-3 py-2 text-sm hover:bg-ink-700"><Settings className="h-4 w-4" />Settings</Link>
          <button onClick={async () => { await api.post("/auth/logout").catch(() => {}); router.push("/login"); }}
            className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-[#ffb4b4] hover:bg-ink-700"><LogOut className="h-4 w-4" />Sign out</button>
        </div>
      )}
    </div>
  );
}

function TopNav() {
  const { me } = useSession();
  const { jurisdiction, setJurisdiction } = useJurisdiction();
  const router = useRouter();
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); router.push("/copilot"); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [router]);
  return (
    <header className="sticky top-0 z-30 flex h-16 items-center gap-3 border-b border-line bg-ink-950/80 px-4 backdrop-blur lg:px-6">
      <GlobalSearch />
      <div className="ml-auto flex items-center gap-2">
        <label className="sr-only" htmlFor="jur">Jurisdiction</label>
        <select id="jur" value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value as "ALL" | "US" | "IN")}
          className="h-9 rounded-lg border border-line bg-ink-900 px-2 text-sm text-text-2 focus:border-cyan focus:outline-none">
          <option value="ALL">All jurisdictions</option><option value="IN">India</option><option value="US">United States</option>
        </select>
        {me && (
          <div className="hidden items-center gap-1.5 rounded-lg border border-line bg-ink-900 px-2.5 py-1.5 text-xs text-text-2 xl:flex" title="Organisation (tenant)">
            <Building2 className="h-3.5 w-3.5 text-text-3" />{me.organization.name}
          </div>
        )}
        <Link href="/copilot" className="hidden h-9 items-center gap-1.5 rounded-lg border border-violet/40 bg-violet/15 px-3 text-sm text-[#d9ccff] hover:bg-violet/25 sm:flex" title="Ask the AI Regulation Copilot (Ctrl+K)">
          <Sparkles className="h-4 w-4" />Ask AI <kbd className="ml-1 rounded border border-violet/40 px-1 text-[10px]">Ctrl K</kbd>
        </Link>
        <Notifications />
        <ProfileMenu />
      </div>
    </header>
  );
}

function MobileNav() {
  const path = usePathname();
  const { can } = useSession();
  return (
    <nav className="scroll-thin flex gap-1 overflow-x-auto border-b border-line px-3 py-2 lg:hidden" aria-label="Main (mobile)">
      {NAV.filter((n) => !n.perm || can(n.perm)).map((n) => (
        <Link key={n.href} href={n.href} className={clsx("whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs",
          (n.href === "/" ? path === "/" : path.startsWith(n.href)) ? "bg-ink-700 text-text" : "text-text-3")}>{n.label}</Link>
      ))}
    </nav>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { me, loading } = useSession();
  if (loading || !me) {
    return (
      <div className="grid min-h-screen place-items-center">
        <div className="flex items-center gap-3 text-sm text-text-2"><FlaskConical className="h-5 w-5 animate-pulse text-cyan" />Loading secure workspace…</div>
      </div>
    );
  }
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopNav />
        <MobileNav />
        <main id="main" className="mx-auto w-full max-w-[1600px] flex-1 px-4 py-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}
