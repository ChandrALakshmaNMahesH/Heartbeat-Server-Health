import { useEffect, useState } from "react";
import { Lock, Send, X } from "lucide-react";
import { api } from "@/api/client";
import { useAction } from "@/hooks/useAction";
import { useFetch } from "@/hooks/useApi";
import { useAuth } from "@/contexts/AuthContext";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";

/* Requests: users write to their broker admin, broker admins to the Modern Algos admin.
   Any page can open the "New request" window with openRequest({...}). */

export const GRANT_LABEL: Record<string, string> = {
  server_health: "See Server Health", logs: "See logs", alerts_ack: "Acknowledge alerts",
};
export interface RequestPrefill { subject?: string; message?: string; kind?: "MESSAGE" | "PERMISSION"; permission?: string; to?: number }
interface Person { id: number; name: string; username: string; role: string; brokers: string[]; has_email: boolean }
export function openRequest(p: RequestPrefill = {}) {
  window.dispatchEvent(new CustomEvent<RequestPrefill>("ma:request", { detail: p }));
}

export function useRequestSummary() {
  const { user } = useAuth();
  const f = useFetch<{ waiting: number; can_receive: boolean; to: string | null; can_write_to_people?: boolean }>(user ? "/requests/summary" : null, {}, 60_000);
  const { reload } = f;
  useEffect(() => {
    const r = () => void reload(true);
    window.addEventListener("ma:requests-changed", r);
    return () => window.removeEventListener("ma:requests-changed", r);
  }, [reload]);
  return f;
}

/** Mounted once in the layout; listens for openRequest(). */
export function RequestHost() {
  const [pre, setPre] = useState<RequestPrefill | null>(null);
  useEffect(() => {
    const on = (e: Event) => setPre((e as CustomEvent<RequestPrefill>).detail || {});
    window.addEventListener("ma:request", on);
    return () => window.removeEventListener("ma:request", on);
  }, []);
  return pre ? <NewRequest pre={pre} onClose={() => setPre(null)} /> : null;
}

function NewRequest({ pre, onClose }: { pre: RequestPrefill; onClose: () => void }) {
  const { user } = useAuth();
  const sum = useRequestSummary();
  const { busy, run } = useAction();
  const isUser = user?.role === "VIEWER" || user?.role === "OPERATOR";
  const [kind, setKind] = useState<"MESSAGE" | "PERMISSION">(pre.kind ?? "MESSAGE");
  const [permission, setPermission] = useState(pre.permission ?? "server_health");
  const [subject, setSubject] = useState(pre.subject ?? "");
  const [message, setMessage] = useState(pre.message ?? "");
  const [broker, setBroker] = useState<number | "">(user?.brokers?.[0]?.id ?? "");
  const isSuper = user?.role === "SUPER_ADMIN";
  const writes = user?.role === "SUPER_ADMIN" || user?.role === "BROKER_ADMIN";
  const people = useFetch<{ items: Person[] }>(writes ? "/requests/people" : null);
  const [to, setTo] = useState<number | "">(pre.to ?? "");
  const [find, setFind] = useState("");
  const target = (people.data?.items ?? []).find((p) => p.id === to);
  const list = (people.data?.items ?? []).filter((p) => !find || `${p.name} ${p.username} ${p.brokers.join(" ")}`.toLowerCase().includes(find.toLowerCase()));
  useEffect(() => {
    if (kind === "PERMISSION" && !pre.subject) setSubject(`Access request: ${GRANT_LABEL[permission]}`);
  }, [kind, permission, pre.subject]);
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  async function send() {
    const ok = await run(() => api.post("/requests", { subject, message, kind, permission: kind === "PERMISSION" ? permission : null,
      broker_id: to ? null : broker || null, to_user_id: to || null }),
      `Sent to ${target ? target.name : sum.data?.to ?? "your admin"}`);
    if (ok) { onClose(); window.dispatchEvent(new Event("ma:requests-changed")); }
  }
  const chip = (on: boolean) => `rounded-lg px-3 py-1.5 text-[13px] font-semibold ${on ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`;
  const owned = new Set((user?.permissions ?? []).map((p) => ({ "server_health.read": "server_health", "logs.read": "logs", "alerts.acknowledge": "alerts_ack" } as Record<string, string>)[p]).filter(Boolean));
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-3" onClick={onClose} role="dialog" aria-modal="true" aria-label="New request" data-testid="new-request">
      <div className="max-h-[92vh] w-full max-w-[560px] overflow-y-auto rounded-2xl bg-pm-surface p-5 shadow-2xl sm:p-6" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <div className="text-[18px] font-bold text-pm-text">{writes ? "New message" : "New request"}</div>
            <div className="text-[13px] text-pm-muted">To <b className="text-pm-text">{target ? target.name : isSuper ? "choose below" : sum.data?.to ?? "…"}</b> — they get it by email and in Requests.</div>
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"><X className="h-5 w-5" /></button>
        </div>
        {writes && (
          <div className="mb-4">
            <div className="mb-1.5 text-[12.5px] font-semibold text-pm-muted">To</div>
            {!isSuper && <button type="button" onClick={() => setTo("")} aria-pressed={to === ""} className={`mb-2 w-full rounded-xl border px-3 py-2 text-left text-[13.5px] ${to === "" ? "border-pm-accent bg-pm-accentbg text-pm-text" : "border-pm-border text-pm-muted"}`}>
              <b>Modern Algos admin</b> <span className="text-pm-muted">— help from Modern Algos</span></button>}
            <input className={`${pmInput} mb-2`} value={find} onChange={(e) => setFind(e.target.value)} placeholder={isSuper ? "Search a broker admin or user" : "Search your users"} aria-label="Search people" data-testid="req-to-search" />
            <div className="max-h-44 space-y-1 overflow-y-auto rounded-xl border border-pm-border p-1" data-testid="req-to-list">
              {list.map((p) => (
                <button key={p.id} type="button" onClick={() => setTo(p.id)} aria-pressed={to === p.id} data-testid={`req-to-${p.username}`}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-[13px] ${to === p.id ? "bg-pm-accent text-white" : "hover:bg-pm-surface2 text-pm-text"}`}>
                  <span className="min-w-0"><b className="block truncate">{p.name}</b><span className={`block truncate text-[12px] ${to === p.id ? "text-white/80" : "text-pm-muted"}`}>{p.role}{p.brokers.length ? ` · ${p.brokers.join(", ")}` : ""}</span></span>
                  {!p.has_email && <span className={`shrink-0 text-[11px] ${to === p.id ? "text-white/80" : "text-amber-700 dark:text-amber-400"}`}>no email — sees it here only</span>}
                </button>
              ))}
              {!list.length && <div className="px-3 py-3 text-[13px] text-pm-muted">{people.data ? "Nobody found." : "Loading…"}</div>}
            </div>
          </div>
        )}
        {isUser && (
          <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Type">
            <button type="button" className={chip(kind === "MESSAGE")} aria-pressed={kind === "MESSAGE"} onClick={() => setKind("MESSAGE")}>Message</button>
            <button type="button" className={chip(kind === "PERMISSION")} aria-pressed={kind === "PERMISSION"} onClick={() => setKind("PERMISSION")} data-testid="kind-permission">Ask for access</button>
          </div>
        )}
        {kind === "PERMISSION" && (
          <div className="mb-4">
            <div className="mb-1.5 text-[12.5px] font-semibold text-pm-muted">Access to</div>
            <div className="flex flex-wrap gap-2">{Object.entries(GRANT_LABEL).map(([k, l]) => (
              <button key={k} type="button" disabled={owned.has(k)} className={`${chip(permission === k)} disabled:opacity-40`} aria-pressed={permission === k} onClick={() => setPermission(k)} title={owned.has(k) ? "You already have this" : undefined}>{l}</button>
            ))}</div>
          </div>
        )}
        {!to && !isSuper && (user?.brokers?.length ?? 0) > 1 && (
          <label className="mb-4 block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Broker</span>
            <select className={pmInput} value={broker} onChange={(e) => setBroker(Number(e.target.value))}>{user!.brokers.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
        )}
        <label className="mb-4 block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Subject</span>
          <input className={pmInput} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} placeholder="What is it about?" data-testid="req-subject" /></label>
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Message</span>
          <textarea className={`${pmInput} h-36 resize-y py-2.5`} value={message} maxLength={5000} onChange={(e) => setMessage(e.target.value)} placeholder="Write your request" data-testid="req-message" /></label>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" className={`${pmBtn} bg-pm-surface2 text-pm-text`} onClick={onClose}>Cancel</button>
          <button type="button" className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !subject.trim() || !message.trim() || (isSuper && !to)} onClick={() => void send()} data-testid="req-send"><Send className="h-4 w-4" />Send</button>
        </div>
      </div>
    </div>
  );
}

/** Shown instead of a page the user has no access to yet. */
export function AskAccess({ grant, what }: { grant: string; what: string }) {
  const { user } = useAuth();
  const sum = useRequestSummary();
  const asked = user?.role === "VIEWER" || user?.role === "OPERATOR";
  return (
    <div className="pm-card mx-auto mt-6 max-w-xl p-8 text-center" data-testid="ask-access">
      <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-pm-accentbg text-pm-accent"><Lock className="h-7 w-7" /></div>
      <div className="text-[18px] font-bold text-pm-text">{what} needs your admin's approval</div>
      <p className="mx-auto mt-1.5 max-w-md text-[13.5px] text-pm-muted">Your account can see the heartbeats of your broker. {asked ? `Ask ${sum.data?.to ?? "your admin"} for access — you will get an email when it is approved.` : ""}</p>
      {asked && <button className={`${pmBtn} mx-auto mt-5 bg-pm-accent text-white`} onClick={() => openRequest({ kind: "PERMISSION", permission: grant })} data-testid="ask-access-btn"><Send className="h-4 w-4" />Ask for access</button>}
    </div>
  );
}
