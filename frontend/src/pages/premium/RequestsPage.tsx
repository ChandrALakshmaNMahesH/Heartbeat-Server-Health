import { useEffect, useState } from "react";
import { Check, Inbox, MailPlus, Send, ShieldCheck, X, XCircle } from "lucide-react";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtStamp } from "@/live/time";
import { openRequest, useRequestSummary } from "@/components/premium/Requests";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";

interface Req { id: number; subject: string; kind: string; permission: string | null; permission_label: string | null; status: string;
  from: string; mine: boolean; to: string; broker: { id: number; code: string; name: string } | null; can_handle: boolean;
  created_at: string; updated_at: string; messages: number; last: string;
  thread?: { id: number; from: string; subject: string; body: string; mine: boolean; created_at: string }[] }

const STATUS: Record<string, string> = {
  OPEN: "bg-pm-accentbg text-pm-accent", ANSWERED: "bg-pm-okbg text-pm-ok", APPROVED: "bg-pm-okbg text-pm-ok",
  REJECTED: "bg-pm-badbg text-pm-bad", CLOSED: "bg-pm-surface2 text-pm-muted",
};
const label = (s: string) => ({ OPEN: "Waiting", ANSWERED: "Answered", APPROVED: "Approved", REJECTED: "Not approved", CLOSED: "Closed" } as Record<string, string>)[s] ?? s;

/** Requests between users, their broker admin and the Modern Algos admin. */
export default function RequestsPage() {
  const { user } = useAuth();
  const { tz } = useLive();
  const sum = useRequestSummary();
  const receives = !!sum.data?.can_receive;
  const [box, setBox] = useState<"inbox" | "sent">("sent");
  useEffect(() => { if (receives) setBox("inbox"); }, [receives]);
  const list = useFetch<{ items: Req[] }>("/requests", { box }, 30_000);
  const [sel, setSel] = useState<number | null>(null);
  const reloadList = list.reload;
  useEffect(() => {
    const r = () => void reloadList(true);
    window.addEventListener("ma:requests-changed", r);
    return () => window.removeEventListener("ma:requests-changed", r);
  }, [reloadList]);
  const items = list.data?.items ?? [];
  const canSend = true;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">Requests</h1>
          <p className="mt-1 text-[13.5px] text-pm-muted">{receives
            ? user?.role === "SUPER_ADMIN" ? "Write to any broker admin or user with New message, and answer what they send you. Everything also goes out by email."
              : user?.role === "BROKER_ADMIN" ? "Write to your users or to Modern Algos with New message; approve or answer what your users send. Everything also goes out by email."
              : "Ask your admin for access or help. You get the answer by email and here."
            : "Ask your admin for access or help. You get the answer by email and here."}</p>
        </div>
        {canSend && <button className={`${pmBtn} bg-pm-accent text-white`} onClick={() => openRequest()} data-testid="new-request-btn"><MailPlus className="h-4 w-4" />{user?.role === "SUPER_ADMIN" || user?.role === "BROKER_ADMIN" ? "New message" : `New request${sum.data?.to ? ` to ${sum.data.to}` : ""}`}</button>}
      </div>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[380px,1fr]">
        <section className="pm-card overflow-hidden">
          {receives && (
            <div className="flex gap-1 border-b border-pm-border p-2" role="tablist">
              {(["inbox", "sent"] as const).map((b) => (
                <button key={b} role="tab" aria-selected={box === b} onClick={() => { setBox(b); setSel(null); }}
                  className={`flex-1 rounded-lg px-3 py-2 text-[13px] font-semibold ${box === b ? "bg-pm-accentbg text-pm-accent" : "text-pm-muted hover:text-pm-text"}`}>
                  {b === "inbox" ? <>To me{!!sum.data?.waiting && <span className="ml-1.5 rounded-md bg-pm-bad px-1.5 text-[11px] text-white">{sum.data.waiting}</span>}</> : "Sent by me"}</button>
              ))}
            </div>
          )}
          {!items.length ? (
            <div className="px-6 py-14 text-center text-[13.5px] text-pm-muted"><Inbox className="mx-auto mb-2 h-8 w-8 opacity-60" />{box === "inbox" ? "No requests for you." : "You have not sent a request yet."}</div>
          ) : (
            <ul className="max-h-[70vh] divide-y divide-pm-border overflow-y-auto">
              {items.map((r) => (
                <li key={r.id}>
                  <button onClick={() => setSel(r.id)} className={`block w-full px-4 py-3 text-left transition hover:bg-pm-surface2 ${sel === r.id ? "bg-pm-surface2" : ""}`} data-testid={`req-${r.id}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-[14px] font-bold text-pm-text">{r.subject}</span>
                      <span className={`shrink-0 rounded-md px-2 py-0.5 text-[11px] font-bold ${STATUS[r.status] ?? ""}`}>{label(r.status)}</span>
                    </div>
                    <div className="mt-0.5 truncate text-[12.5px] text-pm-muted">{box === "inbox" ? `From ${r.from}${r.broker ? ` · ${r.broker.name}` : ""}` : `To ${r.to}`} · {fmtStamp(r.updated_at, tz).replace(/ [A-Z]{2,4}$/, "")}</div>
                    <div className="mt-1 line-clamp-1 text-[12.5px] text-pm-muted">{r.kind === "PERMISSION" && <b className="text-pm-accent">Access: {r.permission_label} · </b>}{r.last}</div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
        {sel ? <Thread id={sel} tz={tz} onChanged={() => window.dispatchEvent(new Event("ma:requests-changed"))} /> : (
          <section className="pm-card hidden items-center justify-center p-10 text-[13.5px] text-pm-muted lg:flex">Choose a request to read and reply.</section>
        )}
      </div>
    </div>
  );
}

function Thread({ id, tz, onChanged }: { id: number; tz: string; onChanged: () => void }) {
  const { data, setData } = useFetch<Req>(`/requests/${id}`);
  const { busy, run } = useAction();
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  useEffect(() => { if (data) setSubject(data.subject.toLowerCase().startsWith("re:") ? data.subject : `Re: ${data.subject}`); setText(""); }, [data?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return <section className="pm-card p-10 text-center text-pm-muted">Loading…</section>;
  async function act(path: string, body: unknown, msg: string) {
    const r = await run(() => api.post<Req>(`/requests/${id}/${path}`, body).then((x) => x.data), msg);
    if (r) { setData(r); setText(""); onChanged(); }
  }
  const open = data.status !== "CLOSED";
  const decide = data.can_handle && data.kind === "PERMISSION" && !["APPROVED", "REJECTED", "CLOSED"].includes(data.status);
  return (
    <section className="pm-card flex min-h-[60vh] flex-col overflow-hidden" data-testid="thread">
      <div className="border-b border-pm-border px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[18px] font-bold text-pm-text">{data.subject}</h2>
          <span className={`rounded-md px-2 py-0.5 text-[12px] font-bold ${STATUS[data.status] ?? ""}`}>{label(data.status)}</span>
        </div>
        <div className="mt-0.5 text-[12.5px] text-pm-muted">From {data.from}{data.broker ? ` (${data.broker.name})` : ""} to {data.to}</div>
        {data.kind === "PERMISSION" && (
          <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl bg-pm-accentbg px-4 py-3 text-[13.5px] text-pm-text">
            <ShieldCheck className="h-5 w-5 text-pm-accent" /><span className="flex-1">Asks for access: <b>{data.permission_label}</b></span>
            {decide && <>
              <button className={`${pmBtn} h-9 bg-pm-ok text-white`} disabled={busy} onClick={() => void act("approve", { message: text || null }, "Approved — the user can use it now")} data-testid="approve"><Check className="h-4 w-4" />Approve</button>
              <button className={`${pmBtn} h-9 bg-pm-surface text-pm-bad ring-1 ring-pm-border`} disabled={busy} onClick={() => void act("reject", { message: text || null }, "Not approved — the user was told")} data-testid="reject"><XCircle className="h-4 w-4" />Reject</button>
            </>}
          </div>
        )}
      </div>
      <div className="flex-1 space-y-3 overflow-y-auto bg-pm-surface2/40 px-5 py-4">
        {(data.thread ?? []).map((m) => (
          <div key={m.id} className={`max-w-[85%] rounded-2xl px-4 py-3 ${m.mine ? "ml-auto bg-pm-accent text-white" : "bg-pm-surface text-pm-text ring-1 ring-pm-border"}`}>
            <div className={`mb-1 text-[12px] font-semibold ${m.mine ? "text-white/80" : "text-pm-muted"}`}>{m.mine ? "You" : m.from} · {fmtStamp(m.created_at, tz)}</div>
            <div className={`mb-1 text-[12.5px] font-bold ${m.mine ? "text-white" : "text-pm-text"}`}>{m.subject}</div>
            <div className="whitespace-pre-wrap text-[14px] leading-relaxed">{m.body}</div>
          </div>
        ))}
      </div>
      {open ? (
        <div className="border-t border-pm-border p-4">
          <input className={`${pmInput} mb-2`} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} aria-label="Subject" data-testid="reply-subject" />
          <textarea className={`${pmInput} h-24 resize-y py-2.5`} value={text} maxLength={5000} onChange={(e) => setText(e.target.value)} placeholder={decide ? "Reply, or add a note and press Approve / Reject" : "Write your reply"} aria-label="Reply" data-testid="reply-text" />
          <div className="mt-2 flex flex-wrap justify-between gap-2">
            <button className={`${pmBtn} bg-pm-surface2 text-pm-muted`} disabled={busy} onClick={() => void act("close", {}, "Request closed")}><X className="h-4 w-4" />Close request</button>
            <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !text.trim()} onClick={() => void act("reply", { message: text, subject }, "Reply sent")} data-testid="reply-send"><Send className="h-4 w-4" />Send reply</button>
          </div>
        </div>
      ) : <div className="border-t border-pm-border px-5 py-3 text-[13px] text-pm-muted">This request is closed.</div>}
    </section>
  );
}
