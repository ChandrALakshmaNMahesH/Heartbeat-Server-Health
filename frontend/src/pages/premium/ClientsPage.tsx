import { AskAccess } from "@/components/premium/Requests";
import { useAuth } from "@/contexts/AuthContext";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, FileText, HeartPulse, Loader2, Search, Users } from "lucide-react";
import { BrokerTabs } from "@/components/premium/BrokerTabs";
import { StatTile } from "@/components/premium/StatTile";
import { useFetch } from "@/hooks/useApi";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtStamp } from "@/live/time";
import { pmInput } from "@/pages/premium/UsersAccessPage";
import { PeriodPicker, defaultPeriod, periodQuery, type Period } from "@/components/premium/Controls";

interface Client { code: string; applications: string[]; first_seen_at: string; last_seen_at: string; lines: number }
interface Logs { code: string; days: number; known: boolean; applications: { name: string; lines: number }[];
  lines: { time: string | null; application: string | null; message: string | null }[] }

/** A broker's clients (codes found in its logs) and every log line of one client. */
export default function ClientsPage() {
  const { can } = useAuth();
  return can("logs.read") ? <ClientsPageInner /> : <AskAccess grant="logs" what="Logs" />;
}

function ClientsPageInner() {
  const { code = "" } = useParams();
  const { brokers, ready } = useLive();
  const [params, setParams] = useSearchParams();
  const selected = params.get("c");
  const view = params.get("v") === "general" ? "general" : "clients";
  const b = brokers.find((x) => x.code === decodeURIComponent(code));
  if (!b) return !ready ? <div className="py-20 text-center text-pm-muted">Loading…</div> : <div className="pm-card mx-auto max-w-lg p-10 text-center text-pm-muted">Broker not found.</div>;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6">
        <div className="mb-1 text-[12.5px] text-pm-muted"><Link to="/" className="hover:text-pm-accent">Overview</Link> / <Link to={`/broker/${encodeURIComponent(b.code)}`} className="hover:text-pm-accent">{b.name}</Link> / Logs</div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">{b.name} <span className="font-medium text-pm-accent">/ Logs</span></h1>
          <BrokerTabs broker={b} />
        </div>
      </div>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="flex rounded-xl bg-pm-surface2 p-1" role="tablist" aria-label="Log view">
          {([["clients", "By client", <Users key="u" className="h-4 w-4" />], ["general", "General logs", <FileText key="f" className="h-4 w-4" />]] as const).map(([k, l, icon]) => (
            <button key={k} role="tab" aria-selected={view === k} data-testid={`logs-tab-${k}`} onClick={() => setParams(k === "general" ? { v: "general" } : {})}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[13px] font-semibold transition ${view === k ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted hover:text-pm-text"}`}>{icon}{l}</button>
          ))}
        </div>
        <p className="text-[12.5px] text-pm-muted">{view === "general" ? "Lines that belong to no client: start-ups, connections, errors, order-book and system messages." : "Lines with a client code (e.g. A124468), grouped per client."}</p>
      </div>
      {view === "general" ? <GeneralLogs brokerId={b.id} />
        : selected ? <ClientLogs brokerId={b.id} code={selected} onBack={() => setParams({})} />
        : <ClientList brokerId={b.id} onOpen={(c) => setParams({ c })} />}
    </div>
  );
}

function ClientList({ brokerId, onOpen }: { brokerId: number; onOpen: (c: string) => void }) {
  const { tz } = useLive();
  const [q, setQ] = useState("");
  const [period, setPeriod] = useState<Period>(defaultPeriod("30"));
  const pq = periodQuery(period);
  const { data, error } = useFetch<{ total: number; items: Client[] }>(`/brokers/${brokerId}/clients`, pq, 60_000);
  const all = useFetch<{ total: number; items: Client[] }>(`/brokers/${brokerId}/clients`, {}, 60_000);
  const items = data?.items ?? [];
  const [app, setApp] = useState("");
  const apps = useMemo(() => [...new Set(items.flatMap((c) => c.applications))].sort(), [items]);
  const shown = useMemo(() => items.filter((c) => (!q.trim() || c.code.toLowerCase().includes(q.trim().toLowerCase())
    || c.applications.some((a) => a.toLowerCase().includes(q.trim().toLowerCase())))
    && (!app || c.applications.includes(app))), [items, q, app]);
  const allItems = all.data?.items ?? [];
  const today = allItems.filter((c) => Date.now() - Date.parse(c.last_seen_at) < 86_400_000).length;
  const typed = q.trim().toUpperCase();
  return (
    <>
      <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-3">
        <StatTile icon={<Users />} value={all.data ? allItems.length : "—"} label="Clients found in the logs" />
        <StatTile icon={<Users />} value={all.data ? today : "—"} label="Active in the last 24 hours" tone="ok" />
        <StatTile icon={<Search />} value={all.data ? allItems.reduce((n, c) => n + c.lines, 0) : "—"} label="Log lines with a client code" />
      </div>
      <FindClient brokerId={brokerId} onOpen={onOpen} />
      <section className="pm-card p-4 sm:p-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[17px] font-bold text-pm-text">Clients <span className="font-normal text-pm-muted">({shown.length})</span></h2>
          <PeriodPicker value={period} onChange={setPeriod} />
        </div>
        <div className="mb-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Application">
          <span className="mr-1 text-[12.5px] font-semibold text-pm-muted">Application</span>
          <button type="button" onClick={() => setApp("")} aria-pressed={!app} className={`ctl-preset ${!app ? "ctl-preset-on" : ""}`}>All</button>
          {apps.map((a) => <button key={a} type="button" onClick={() => setApp(app === a ? "" : a)} aria-pressed={app === a} className={`ctl-preset ${app === a ? "ctl-preset-on" : ""}`}>{a}</button>)}
        </div>
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-pm-muted" />
            <input className={`${pmInput} pl-9`} placeholder="Search a client code (e.g. A124468) or application" value={q} onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && typed) onOpen(typed); }} aria-label="Search clients" data-testid="client-search" />
          </div>
          {typed && <button className="rounded-xl bg-pm-accent px-4 py-2 text-[13px] font-semibold text-white" onClick={() => onOpen(typed)}>Open logs of {typed}</button>}
        </div>
        {error ? <p className="text-pm-bad">{error}</p> : !data ? <p className="text-pm-muted">Loading…</p> : !shown.length ? (
          <p className="py-8 text-center text-[13.5px] text-pm-muted">{items.length ? "No client matches." : allItems.length ? "No client was active in this period." : "No client codes found yet. They appear about 2 minutes after log lines containing “clientcode” arrive."}</p>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-pm-border"><table className="w-full min-w-[720px] text-[13px]" data-testid="client-table">
            <thead><tr className="bg-pm-surface2 text-left text-[12px] text-pm-muted">{["Client code", "Applications", "Log lines (all)", "First seen", "Last seen"].map((h) => <th key={h} className="px-3 py-2.5 font-bold">{h}</th>)}</tr></thead>
            <tbody>{shown.map((c) => (
              <tr key={c.code} className="cursor-pointer border-t border-pm-border hover:bg-pm-surface2" onClick={() => onOpen(c.code)} data-testid={`client-${c.code}`}>
                <td className="px-3 py-2.5 font-mono text-[13.5px] font-bold text-pm-accent">{c.code}</td>
                <td className="px-3 py-2.5 text-pm-text">{c.applications.join(", ") || "—"}</td>
                <td className="px-3 py-2.5 tabular-nums text-pm-text">{c.lines.toLocaleString("en-IN")}</td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-pm-muted">{fmtStamp(c.first_seen_at, tz)}</td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-pm-text">{fmtStamp(c.last_seen_at, tz)}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}

function ClientLogs({ brokerId, code, onBack }: { brokerId: number; code: string; onBack: () => void }) {
  const { tz } = useLive();
  const [days, setDays] = useState(7);
  const [app, setApp] = useState<string | null>(null);
  const { data, error, loading } = useFetch<Logs>(`/brokers/${brokerId}/clients/${encodeURIComponent(code)}/logs`, { days, app: app || undefined });
  return (
    <section className="pm-card p-4 sm:p-6" data-testid="client-logs">
      <button onClick={onBack} className="mb-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-pm-muted hover:text-pm-accent"><ArrowLeft className="h-4 w-4" />All clients</button>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[20px] font-bold text-pm-text">Client <span className="font-mono text-pm-accent">{code}</span></h2>
        <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Period">
          {[1, 7, 30, 90].map((d) => (
            <button key={d} onClick={() => setDays(d)} aria-pressed={days === d}
              className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${days === d ? "bg-pm-accent text-white" : "text-pm-muted hover:text-pm-text"}`}>{d === 1 ? "24 hours" : `${d} days`}</button>
          ))}
        </div>
      </div>
      {data && (
        <div className="mb-4 flex flex-wrap gap-2" data-testid="app-filter">
          <button onClick={() => setApp(null)} className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${!app ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`}>All applications</button>
          {data.applications.map((a) => (
            <button key={a.name} onClick={() => setApp(a.name)} className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${app === a.name ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-text hover:text-pm-accent"}`}>
              {a.name} <span className="opacity-70">{a.lines}</span></button>
          ))}
        </div>
      )}
      {error ? <p className="text-pm-bad">{error}</p> : !data ? <div className="flex items-center gap-2 py-10 text-pm-muted"><Loader2 className="h-5 w-5 animate-spin" />Reading Elasticsearch…</div> : !data.lines.length ? (
        <p className="py-8 text-center text-[13.5px] text-pm-muted">No log lines mention {code} in this period.</p>
      ) : (
        <ul className={`divide-y divide-pm-border rounded-xl border border-pm-border ${loading ? "opacity-60" : ""}`}>
          {data.lines.map((l, i) => (
            <li key={i} className="flex flex-col gap-1 px-3 py-2.5 sm:flex-row sm:gap-4">
              <span className="shrink-0 font-mono text-[12px] tabular-nums text-pm-muted sm:w-[170px]">{fmtStamp(l.time, tz)}</span>
              <span className="w-fit shrink-0 rounded-md bg-pm-surface2 px-2 py-0.5 text-[11.5px] font-bold text-pm-text sm:w-[170px] sm:truncate">{l.application || "—"}</span>
              <span className="min-w-0 break-words font-mono text-[12.5px] text-pm-text">{highlight(l.message || "", code)}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-[12px] text-pm-muted">Read directly from Elasticsearch: every line of this broker that contains {code} (latest 300).</p>
    </section>
  );
}

interface General { keyword: string; days: number; applications: { name: string; lines: number }[];
  lines: { time: string | null; application: string | null; message: string | null }[] }
const ERR = /(error|exception|failed|failure|fatal|timeout)/i;

/** The broker's log lines without a client code. */
function GeneralLogs({ brokerId }: { brokerId: number }) {
  const { tz } = useLive();
  const [days, setDays] = useState(1);
  const [app, setApp] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [errors, setErrors] = useState(false);
  const [beats, setBeats] = useState(false);
  const { data, error, loading } = useFetch<General>(`/brokers/${brokerId}/general-logs`,
    { days, app: app || undefined, q: q || undefined, errors: errors || undefined, heartbeats: beats || undefined }, 30_000);
  const chip = (on: boolean) => `inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${on ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`;
  return (
    <section className="pm-card p-4 sm:p-6" data-testid="general-logs">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <form className="relative min-w-[240px] flex-1" onSubmit={(e) => { e.preventDefault(); setQ(text.trim()); }}>
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-pm-muted" />
          <input className={`${pmInput} pl-9`} placeholder="Search the text, e.g. gateway or order book (Enter)" value={text} onChange={(e) => setText(e.target.value)} aria-label="Search general logs" data-testid="general-search" />
        </form>
        <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Period">
          {[1, 7, 30].map((d) => (
            <button key={d} onClick={() => setDays(d)} aria-pressed={days === d}
              className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${days === d ? "bg-pm-accent text-white" : "text-pm-muted hover:text-pm-text"}`}>{d === 1 ? "24 hours" : `${d} days`}</button>
          ))}
        </div>
      </div>
      <div className="mb-4 flex flex-wrap gap-2" data-testid="general-filters">
        <button className={chip(errors)} aria-pressed={errors} onClick={() => setErrors(!errors)} data-testid="general-errors"><AlertTriangle className="h-3.5 w-3.5" />Errors only</button>
        <button className={chip(beats)} aria-pressed={beats} onClick={() => setBeats(!beats)}><HeartPulse className="h-3.5 w-3.5" />Show heartbeat lines</button>
        <span className="mx-1 hidden w-px bg-pm-border sm:block" />
        <button onClick={() => setApp(null)} className={chip(!app)}>All applications</button>
        {(data?.applications ?? []).map((a) => (
          <button key={a.name} onClick={() => setApp(a.name)} className={chip(app === a.name)}>{a.name} <span className="opacity-70">{a.lines}</span></button>
        ))}
      </div>
      {error ? <p className="text-pm-bad">{error}</p> : !data ? <div className="flex items-center gap-2 py-10 text-pm-muted"><Loader2 className="h-5 w-5 animate-spin" />Reading Elasticsearch…</div> : !data.lines.length ? (
        <p className="py-8 text-center text-[13.5px] text-pm-muted">No general log lines{q ? ` containing “${q}”` : ""}{errors ? " with an error" : ""} in this period.</p>
      ) : (
        <ul className={`divide-y divide-pm-border rounded-xl border border-pm-border ${loading ? "opacity-60" : ""}`}>
          {data.lines.map((l, i) => {
            const bad = ERR.test(l.message || "");
            return (
              <li key={i} className={`flex flex-col gap-1 px-3 py-2.5 sm:flex-row sm:gap-4 ${bad ? "bg-pm-badbg/60" : ""}`}>
                <span className="shrink-0 font-mono text-[12px] tabular-nums text-pm-muted sm:w-[170px]">{fmtStamp(l.time, tz)}</span>
                <span className="w-fit shrink-0 rounded-md bg-pm-surface2 px-2 py-0.5 text-[11.5px] font-bold text-pm-text sm:w-[170px] sm:truncate">{l.application || "—"}</span>
                <span className={`min-w-0 break-words font-mono text-[12.5px] ${bad ? "text-pm-bad" : "text-pm-text"}`}>{q ? highlight(l.message || "", q, true) : l.message}</span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 text-[12px] text-pm-muted">Read directly from Elasticsearch: this broker's lines without “{data?.keyword ?? "clientcode"}”{beats ? "" : ", heartbeat lines left out"} (latest 300). Lines with an error word are marked red.</p>
    </section>
  );
}

function highlight(text: string, code: string, anyCase = false) {
  const i = anyCase ? text.toLowerCase().indexOf(code.toLowerCase()) : text.indexOf(code);
  if (i < 0) return text;
  return <>{text.slice(0, i)}<mark className="rounded bg-pm-accentbg px-0.5 text-pm-accent">{code}</mark>{text.slice(i + code.length)}</>;
}


interface Found { code: string; lines: number; applications: string[]; last_seen_at: string | null; sample: string }

/** Client code not known? Search any detail from the logs (order number, symbol, amount, IP ...) to find whose it is. */
function FindClient({ brokerId, onOpen }: { brokerId: number; onOpen: (c: string) => void }) {
  const { tz } = useLive();
  const [text, setText] = useState("");
  const [period, setPeriod] = useState<Period>(defaultPeriod("1"));
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const t = setTimeout(() => setDebounced(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const badDates = period.kind === "custom" && period.to < period.from;
  const query = debounced && !badDates ? { q: debounced, ...periodQuery(period) } : null;
  const { data, error, loading } = useFetch<{ items: Found[]; lines_read: number }>(query ? `/brokers/${brokerId}/clients/find` : null, query ?? {});
  const typing = text.trim() !== debounced;
  const mark = (line: string, q: string) => {
    const i = line.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0) return line;
    const from = Math.max(0, i - 60);
    return <>{from > 0 && "…"}{line.slice(from, i)}<mark className="rounded bg-amber-300/60 px-0.5 text-pm-text dark:bg-amber-400/30">{line.slice(i, i + q.length)}</mark>{line.slice(i + q.length, i + q.length + 120)}</>;
  };
  return (
    <section className="find-card mb-6" data-testid="find-client">
      <div className="flex flex-wrap items-start gap-4">
        <div className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-pm-accent text-white shadow-lg shadow-blue-500/25"><Search className="h-5 w-5" /></div>
        <div className="min-w-0 flex-1">
          <h2 className="text-[17px] font-bold text-pm-text">Don't know the client code?</h2>
          <p className="text-[13px] text-pm-muted">Type anything you know from the client's activity — an order number, a symbol, an amount, a strategy name — and see which client it belongs to.</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <div className="relative min-w-[260px] flex-1">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-pm-muted" />
              <input className={`${pmInput} h-11 pl-10 pr-10 text-[14.5px]`} value={text} onChange={(e) => setText(e.target.value)}
                placeholder="Start typing — e.g. 402796, BANKNIFTY, 25950PE" aria-label="Detail to search" data-testid="find-text" autoComplete="off" />
              {(typing || loading) && text.trim() && <Loader2 className="absolute right-3.5 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-pm-accent" />}
            </div>
            <PeriodPicker value={period} onChange={setPeriod} />
          </div>
        </div>
      </div>
      {query && (
        <div className="mt-4" aria-live="polite">
          {error ? <p className="text-[13px] text-pm-bad">{error}</p> : !data ? <p className="text-[13px] text-pm-muted">Searching the logs…</p> : !data.items.length ? (
            <p className="rounded-xl bg-pm-surface2 px-4 py-3 text-[13px] text-pm-muted">No client's log lines contain “{query.q}” in this period. Try a shorter part of it, or a longer period.</p>
          ) : (
            <>
              <div className="mb-2 text-[12.5px] text-pm-muted">“{query.q}” appears in the logs of {data.items.length} client{data.items.length > 1 ? "s" : ""}{data.items.length > 40 ? " — showing the first 40, type more to narrow it down" : ""}:</div>
              <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
                {data.items.slice(0, 40).map((f) => (
                  <button key={f.code} type="button" onClick={() => onOpen(f.code)} className="find-hit" data-testid={`found-${f.code}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[16px] font-extrabold text-pm-accent">{f.code}</span>
                      <span className="text-[12px] text-pm-muted">{f.lines} line{f.lines > 1 ? "s" : ""} · last {f.last_seen_at ? fmtStamp(f.last_seen_at, tz) : "—"}</span>
                    </div>
                    <div className="mt-0.5 text-[12px] text-pm-muted">{f.applications.join(", ")}</div>
                    <div className="mt-2 line-clamp-2 rounded-lg bg-pm-surface2 px-2.5 py-1.5 text-left font-mono text-[11.5px] text-pm-text">{mark(f.sample, query.q)}</div>
                    <div className="mt-2 text-right text-[12px] font-semibold text-pm-accent">Open this client's logs →</div>
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}
