import { useAuth } from "@/contexts/AuthContext";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ChevronDown, Database, Gauge, HeartPulse, Mail, Maximize2, Minimize2, Server, ServerOff } from "lucide-react";
import { useFetch } from "@/hooks/useApi";
import { useLive } from "@/layouts/PremiumLayout";
import { Elapsed, fmtStamp, useNow } from "@/live/time";
import type { LiveApp, LiveBroker } from "@/live/types";

/* ------------------------------------------------------------------ data */
export interface Disk { name: string; used_pct: number | null }
export interface Srv { id: string; name: string; host_name?: string | null; up: boolean; broker_code: string | null; cpu_pct: number | null;
  memory?: { used_pct: number | null }; swap?: { used_pct: number | null }; disks: Disk[] }
export interface SrvResp { servers: Srv[]; unlinked: number }
export interface Alert { server: string; broker_code: string | null; metric: string; item: string | null; value: number | null; level: string; since: string }
export interface Note { id: number; kind: string; severity: string | null; subject: string; status: string; created_at: string }

const WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"];
const word = (n: number) => WORDS[n] ?? String(n);
const METRIC: Record<string, string> = { cpu: "CPU", memory: "Memory", pagefile: "Page file", cache: "Cache", disk: "Drive", status: "Server" };
export const v = (name: string) => `var(--dk-${name})`;
const OPEN_KEY = "pm.home.open";

export function clock(now: number, tz: string) {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short", hour12: false })
    .formatToParts(new Date(now));
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return { min: Number(get("hour")) * 60 + Number(get("minute")), sec: Number(get("second")),
    weekday: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(get("weekday")) };
}
const hm = (m: number) => { const h = Math.floor(m / 60), mm = m % 60; return `${((h + 11) % 12) + 1}:${String(mm).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
/** Display window of the trading-day strip: 8:30 AM to 4:30 PM. */
export const OPEN = 9 * 60 + 15, CLOSE = 15 * 60 + 30, PRE = 9 * 60, START = 8 * 60 + 30, END = 16 * 60 + 30;
const pad = (n: number) => String(n).padStart(2, "0");
const countdown = (secs: number) => `${pad(Math.floor(secs / 3600))}:${pad(Math.floor((secs % 3600) / 60))}:${pad(secs % 60)}`;
/** "Market closes: 02:03:15" while open, otherwise "Market opens: hh:mm:ss" (to the next weekday's 9:15 AM). */
export function session(min: number, weekday: number, sec = 0) {
  const t = min * 60 + sec;
  const isDay = weekday >= 1 && weekday <= 5;
  if (isDay && min >= OPEN && min < CLOSE) return { label: `Market closes: ${countdown(CLOSE * 60 - t)}`, tone: "open" as const };
  let days = 0, d = weekday;
  if (!(isDay && min < OPEN)) { do { days += 1; d = (d + 1) % 7; } while (d === 0 || d === 6); }
  const left = days * 86400 + OPEN * 60 - t;
  return { label: `Market opens: ${left >= 86400 ? `${Math.floor(left / 86400)} d ` : ""}${countdown(left % 86400)}`, tone: isDay && min >= PRE && min < OPEN ? "pre" as const : "rest" as const };
}
export const worst = (xs: (number | null | undefined)[]) => { const a = xs.filter((x): x is number => typeof x === "number"); return a.length ? Math.max(...a) : null; };
const level = (p: number | null) => (p === null ? "muted" : p >= 90 ? "bad" : p >= 75 ? "warn" : "ok");
const pct = (p: number | null | undefined) => (p === null || p === undefined ? "—" : `${p.toFixed(0)}%`);

function loadOpen(): string[] { try { return JSON.parse(localStorage.getItem(OPEN_KEY) || "[]"); } catch { return []; } }
function saveOpen(x: string[]) { try { localStorage.setItem(OPEN_KEY, JSON.stringify(x)); } catch { /* per-browser convenience only */ } }

/* ------------------------------------------------------------------ page */
export default function HomePage() {
  const { ready, apps, brokers, tz, esStatus, worker } = useLive();
  const now = useNow();
  const canSH = useAuth().can("server_health.read");
  const srv = useFetch<SrvResp>(canSH ? "/server-health" : null, { range: "1h" }, 30_000);
  const alerts = useFetch<{ items: Alert[] }>("/resource-alerts", {}, 30_000);
  const notes = useFetch<{ items: Note[] }>("/notifications", {}, 60_000);
  const [open, setOpen] = useState<string[]>(loadOpen);
  const setOpenSaved = (x: string[]) => { setOpen(x); saveOpen(x); };

  const stats = useMemo(() => {
    const live = apps.filter((a) => a.status !== "DISABLED");
    return { total: live.length, up: live.filter((a) => a.status === "UP").length,
      down: live.filter((a) => a.status === "DOWN").sort((a, b) => (a.last_status_change_at ?? "").localeCompare(b.last_status_change_at ?? "")),
      unknown: live.filter((a) => a.status === "UNKNOWN").length };
  }, [apps]);
  const servers = srv.data?.servers ?? [];
  const srvDown = servers.filter((s) => !s.up);
  const hot = (alerts.data?.items ?? []).filter((a) => a.metric !== "status");
  const { min, sec, weekday } = clock(now, tz);
  const sess = session(min, weekday, sec);
  const date = new Intl.DateTimeFormat("en-IN", { timeZone: tz, weekday: "long", day: "numeric", month: "long" }).format(new Date(now));
  if (!ready) return <div className="py-24 text-center text-pm-muted">Connecting to the live feed…</div>;

  const headline = stats.down.length
    ? `${word(stats.down.length)} application${stats.down.length > 1 ? "s are" : " is"} stopped.`
    : stats.total ? `All ${stats.total} applications are running.` : "Waiting for the first heartbeats.";
  const serverLine = servers.length
    ? `${servers.length - srvDown.length} of ${servers.length} servers reporting${hot.length ? `, ${hot.length} reading${hot.length > 1 ? "s" : ""} above the alert line` : ", all within limits"}.`
    : "No servers linked yet.";
  const allOpen = brokers.length > 0 && brokers.every((b) => open.includes(b.code));

  return (
    <div className="mx-auto max-w-[1400px]" data-testid="home">
      <section className="ma-deck relative overflow-hidden rounded-[28px] px-5 pb-6 pt-6 sm:px-9 sm:pb-8 sm:pt-8" data-testid="deck">
        <div className="relative flex flex-wrap items-center justify-between gap-x-6 gap-y-2 text-[13.5px]" style={{ color: v("muted") }}>
          <span>{date}</span>
          <span className="inline-flex items-center gap-2 font-semibold tabular-nums" data-testid="session"
            style={{ color: sess.tone === "open" ? v("ok") : sess.tone === "pre" ? v("warn") : v("muted") }}>
            <span className={`h-2 w-2 rounded-full ${sess.tone === "open" ? "ma-blink" : ""}`} style={{ background: "currentColor" }} />{sess.label}
          </span>
        </div>
        <h1 className="relative mt-5 max-w-[22ch] font-display text-[34px] font-[650] leading-[1.04] tracking-[-0.02em] sm:text-[52px]" style={{ color: v("text") }} data-testid="headline">{headline}</h1>
        <p className="relative mt-3 max-w-[70ch] text-[15px] leading-relaxed" style={{ color: v("soft") }}>
          {stats.up} of {stats.total} running across {brokers.length} broker{brokers.length === 1 ? "" : "s"}{stats.unknown ? `, ${stats.unknown} not reporting yet` : ""}. {serverLine}
        </p>
        <SessionStrip min={min} weekend={weekday === 0 || weekday === 6} />

        <div className="relative mt-8 flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-display text-[22px] font-[650] tracking-[-0.01em]" style={{ color: v("text") }}>Brokers</h2>
          <button type="button" onClick={() => setOpenSaved(allOpen ? [] : brokers.map((b) => b.code))} data-testid="toggle-all"
            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold" style={{ background: v("chip"), color: v("text") }}>
            {allOpen ? <><Minimize2 className="h-4 w-4" />Minimise all</> : <><Maximize2 className="h-4 w-4" />Expand all</>}</button>
        </div>
        <div className="relative mt-3 overflow-hidden rounded-[20px]" style={{ border: `1px solid ${v("line")}` }} data-testid="pulse-field">
          <div className="ma-sweep pointer-events-none absolute inset-y-0 z-0 w-24" aria-hidden />
          <ul className="relative">
            {brokers.map((b) => (
              <Lane key={b.id} b={b} apps={apps} servers={servers} alerts={alerts.data?.items ?? []}
                open={open.includes(b.code)} onToggle={() => setOpenSaved(open.includes(b.code) ? open.filter((x) => x !== b.code) : [...open, b.code])} />
            ))}
          </ul>
          {(srv.data?.unlinked ?? 0) > 0 && (
            <Link to="/servers/setup" className="relative flex items-center gap-2 px-5 py-3 text-[13px] font-semibold hover:underline" style={{ borderTop: `1px solid ${v("line")}`, color: v("warn") }}>
              <Server className="h-4 w-4" />{srv.data!.unlinked} server{srv.data!.unlinked > 1 ? "s are" : " is"} not linked to a broker — link them in Server Health Setup</Link>
          )}
          <div className="relative flex flex-wrap gap-x-5 gap-y-1 px-5 py-3 text-[12px]" style={{ borderTop: `1px solid ${v("line")}`, color: v("muted") }}>
            <span className="inline-flex items-center gap-2"><i className="ma-dot ma-dot-up !h-2.5 !w-2.5" />Running</span>
            <span className="inline-flex items-center gap-2"><i className="ma-dot ma-dot-down !h-2.5 !w-2.5" />Stopped</span>
            <span className="inline-flex items-center gap-2"><i className="ma-dot ma-dot-unk !h-2.5 !w-2.5" />Not reporting yet</span>
            <span>Server figures come from Prometheus; each bar shows the busiest server of that broker. Open a broker to see every server.</span>
          </div>
        </div>
      </section>

      <ActionNeeded tz={tz} esDown={esStatus === "DOWN"} workerOff={worker !== "RUNNING"} brokers={brokers} down={stats.down}
        srvDown={srvDown} hot={hot} notes={(notes.data?.items ?? []).filter((n) => n.kind !== "REPORT" && n.kind !== "TEST").slice(0, 4)} />
    </div>
  );
}

/* ------------------------------------------------------------ deck parts */
export function SessionStrip({ min, weekend }: { min: number; weekend: boolean }) {
  const pos = (m: number) => `${((Math.min(Math.max(m, START), END) - START) / (END - START)) * 100}%`;
  const ticks: [number, string][] = [[START, "8:30 AM"], [10 * 60, "10 AM"], [12 * 60, "12 PM"], [14 * 60, "2 PM"], [END, "4:30 PM"]];
  return (
    <div className="relative mt-7" aria-label="Trading day, 8:30 AM to 4:30 PM" data-testid="session-strip">
      <div className="relative h-9">
        <div className="absolute inset-x-0 top-3 h-3 rounded-full" style={{ background: v("track") }} />
        {!weekend && <>
          <div className="absolute top-3 h-3 rounded-l-full opacity-80" style={{ left: pos(PRE), width: `calc(${pos(OPEN)} - ${pos(PRE)})`, background: v("pre") }} title="Pre-open 9:00–9:15 AM" />
          <div className="absolute top-3 h-3 opacity-80" style={{ left: pos(OPEN), width: `calc(${pos(CLOSE)} - ${pos(OPEN)})`, background: v("mkt") }} title="Market 9:15 AM – 3:30 PM" />
        </>}
        {[8 * 60 + 30].map((m) => (
          <span key={m} className="absolute top-1 -ml-[7px] h-[14px] w-[14px] rounded-full border-2 bg-[#5b8cff]" style={{ left: pos(m), borderColor: v("track") }} title={`Server Health report at ${hm(m)}`} />
        ))}
        {min >= START && min <= END && (
          <span className="absolute -top-0.5 bottom-0 w-[2px] rounded" style={{ left: pos(min), background: v("now") }} data-testid="now-marker">
            <span className="absolute -top-5 left-1/2 -translate-x-1/2 whitespace-nowrap text-[11.5px] font-semibold">now</span>
          </span>
        )}
      </div>
      <div className="relative mt-1 h-4 text-[11.5px]" style={{ color: v("muted") }}>
        {ticks.map(([m, l], i) => <span key={m} className={`absolute whitespace-nowrap ${i === 0 ? "" : i === ticks.length - 1 ? "-translate-x-full" : "-translate-x-1/2"}`} style={{ left: pos(m) }}>{l}</span>)}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[12px]" style={{ color: v("muted") }}>
        <span className="inline-flex items-center gap-1.5"><i className="h-2 w-4 rounded-full" style={{ background: v("pre") }} />Pre-open</span>
        <span className="inline-flex items-center gap-1.5"><i className="h-2 w-4 rounded-full" style={{ background: v("mkt") }} />Market 9:15 AM – 3:30 PM</span>
        <span className="inline-flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-full bg-[#5b8cff]" />Morning report 8:30 AM (evening report 5:30 PM)</span>
      </div>
    </div>
  );
}

export function Meter({ label, p }: { label: string; p: number | null | undefined }) {
  const lv = level(p ?? null);
  return (
    <span className="grid min-w-[92px] flex-1 gap-1">
      <span className="flex items-baseline justify-between gap-2 text-[12px]" style={{ color: v("muted") }}>{label}
        <b className="text-[13px]" style={{ color: v(lv) }}>{pct(p)}</b></span>
      <span className="ma-meter"><i style={{ width: `${Math.min(100, p ?? 0)}%`, background: v(lv) }} /></span>
    </span>
  );
}

/** One broker: a summary row (minimised by default) that opens to its applications and servers. */
function Lane({ b, apps, servers, alerts, open, onToggle }: { b: LiveBroker; apps: LiveApp[]; servers: Srv[]; alerts: Alert[]; open: boolean; onToggle: () => void }) {
  const mine = apps.filter((a) => a.broker_id === b.id && a.status !== "DISABLED")
    .sort((x, y) => (x.status === "DOWN" ? 0 : 1) - (y.status === "DOWN" ? 0 : 1) || x.name.localeCompare(y.name));
  const down = mine.filter((a) => a.status === "DOWN").length;
  const ss = servers.filter((s) => (s.broker_code ?? "").toUpperCase() === b.code.toUpperCase());
  const upS = ss.filter((s) => s.up).length;
  const openAlerts = alerts.filter((a) => (a.broker_code ?? "").toUpperCase() === b.code.toUpperCase()).length;
  const base = `/broker/${encodeURIComponent(b.code)}`;
  return (
    <li style={{ borderBottom: `1px solid ${v("line")}`, background: open ? v("lane-open") : v("lane") }} data-testid={`lane-${b.code}`}>
      <div className="grid grid-cols-1 items-center gap-3 px-5 py-4 lg:grid-cols-[minmax(170px,1fr)_minmax(0,1.7fr)_minmax(300px,1.6fr)_auto] lg:gap-6">
        <button type="button" onClick={onToggle} aria-expanded={open} className="min-w-0 text-left" data-testid={`lane-toggle-${b.code}`}>
          <span className="block truncate font-display text-[20px] font-[620] tracking-[-0.01em]">{b.name}</span>
          <span className="text-[13px] font-semibold" style={{ color: down ? v("bad") : mine.length ? v("ok") : v("muted") }}>
            {mine.length ? `${mine.length - down} running, ${down} stopped` : "No applications yet"}</span>
        </button>
        <div className="flex flex-wrap items-center gap-[7px]" aria-label="Applications">
          {mine.map((a) => (
            <Link key={a.id} to={`${base}/app/${a.id}`} title={`${a.name} — ${a.status === "UP" ? "running" : a.status === "DOWN" ? "stopped" : "not reporting yet"}`}
              aria-label={`${a.name}: ${a.status === "UP" ? "running" : a.status === "DOWN" ? "stopped" : "not reporting yet"}`}
              className={`ma-dot ${a.status === "UP" ? "ma-dot-up" : a.status === "DOWN" ? "ma-dot-down" : "ma-dot-unk"}`} />
          ))}
        </div>
        <div className="min-w-0" data-testid={`lane-servers-${b.code}`}>
          {!ss.length ? <span className="text-[13px]" style={{ color: v("muted") }}>No servers linked to this broker</span> : (
            <div className="grid gap-2">
              <span className="flex flex-wrap items-center gap-x-3 text-[13px] font-semibold" style={{ color: upS < ss.length ? v("bad") : v("text") }}>
                <span className="inline-flex items-center gap-1.5"><Server className="h-4 w-4 opacity-70" />{ss.length} server{ss.length > 1 ? "s" : ""}, {upS === ss.length ? "all up" : `${ss.length - upS} down`}</span>
                {openAlerts > 0 && <span className="inline-flex items-center gap-1" style={{ color: v("warn") }}><AlertTriangle className="h-3.5 w-3.5" />{openAlerts} above the line</span>}
              </span>
              <span className="flex gap-3">
                <Meter label="CPU" p={worst(ss.map((s) => s.cpu_pct))} />
                <Meter label="RAM" p={worst(ss.map((s) => s.memory?.used_pct))} />
                <Meter label="Disk" p={worst(ss.flatMap((s) => s.disks.map((d) => d.used_pct)))} />
              </span>
            </div>
          )}
        </div>
        <button type="button" onClick={onToggle} aria-label={open ? `Minimise ${b.name}` : `Expand ${b.name}`}
          className="hidden h-9 w-9 place-items-center justify-self-end rounded-full lg:grid" style={{ background: v("chip") }}>
          <ChevronDown className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} /></button>
      </div>
      {open && (
        <div className="grid grid-cols-1 gap-6 px-5 pb-5 lg:grid-cols-2" data-testid={`lane-detail-${b.code}`}>
          <div>
            <div className="mb-2 flex items-baseline justify-between text-[13px] font-semibold"><span>Applications</span>
              <Link to={`${base}/heartbeat`} className="font-semibold hover:underline" style={{ color: v("muted") }}>Open Heartbeat</Link></div>
            <ul className="overflow-hidden rounded-xl" style={{ border: `1px solid ${v("line")}` }}>
              {mine.map((a) => (
                <li key={a.id} style={{ borderBottom: `1px solid ${v("line")}` }}>
                  <Link to={`${base}/app/${a.id}`} className="flex items-center gap-3 px-3 py-2 text-[13px] hover:opacity-80">
                    <i className={`ma-dot !h-2.5 !w-2.5 ${a.status === "UP" ? "ma-dot-up" : a.status === "DOWN" ? "ma-dot-down" : "ma-dot-unk"}`} />
                    <span className="min-w-0 flex-1 truncate font-semibold">{a.name}</span>
                    <span className="shrink-0 text-[12px]" style={{ color: a.status === "DOWN" ? v("bad") : v("muted") }}>
                      {a.status === "DOWN" ? <>stopped <Elapsed since={a.last_status_change_at} /></> : a.status === "UP" ? <>beat <Elapsed since={a.last_heartbeat_at} /></> : "not reporting yet"}</span>
                  </Link>
                </li>
              ))}
              {!mine.length && <li className="px-3 py-2 text-[13px]" style={{ color: v("muted") }}>No applications yet.</li>}
            </ul>
          </div>
          <div>
            <div className="mb-2 flex items-baseline justify-between text-[13px] font-semibold"><span>Servers</span>
              <Link to={`${base}/servers`} className="font-semibold hover:underline" style={{ color: v("muted") }}>Open Server Health</Link></div>
            {!ss.length ? <p className="rounded-xl px-3 py-3 text-[13px]" style={{ border: `1px solid ${v("line")}`, color: v("muted") }}>No servers are linked to {b.name}. An administrator links them in Server Health Setup.</p> : (
              <ul className="grid gap-3">
                {ss.map((s) => (
                  <li key={s.id} className="rounded-xl px-3 py-3" style={{ border: `1px solid ${v("line")}` }}>
                    <div className="mb-2 flex items-center justify-between gap-2 text-[13.5px]">
                      <span className="min-w-0 truncate font-semibold">{s.name}{s.host_name && s.host_name !== s.name ? <span className="font-normal" style={{ color: v("muted") }}> ({s.host_name})</span> : null}</span>
                      <span className="shrink-0 text-[12px] font-bold" style={{ color: s.up ? v("ok") : v("bad") }}>{s.up ? "Up" : "Not reporting"}</span>
                    </div>
                    <div className="flex flex-wrap gap-3">
                      <Meter label="CPU" p={s.cpu_pct} /><Meter label="RAM" p={s.memory?.used_pct} /><Meter label="Page file" p={s.swap?.used_pct} />
                      {s.disks.map((d) => <Meter key={d.name} label={`Disk ${d.name}`} p={d.used_pct} />)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

/* --------------------------------------------------------- action needed */
const TAGS: Record<string, string> = { "HEARTBEAT MISSING": "Heartbeat missing", "HEARTBEAT RESTORED": "Heartbeat restored",
  "RESOURCE WARNING": "Warning", "RESOURCE CRITICAL": "Critical", "RESOLVED": "Back to normal", "SERVER DOWN": "Server not reporting" };
function mailTitle(subject: string) {
  const tags = [...subject.matchAll(/\[([^\]]+)\]/g)].map((m) => m[1]);
  const rest = subject.replace(/\[[^\]]+\]\s*/g, "").trim();
  const tag = tags.slice(1).filter((x) => x !== "REMINDER").map((x) => TAGS[x] ?? x)[0] ?? "";
  return { title: tag ? `${tag}${rest ? `: ${rest}` : ""}` : rest, who: tags[0] ?? "" };
}

export function ActionNeeded({ tz, esDown, workerOff, brokers, down, srvDown, hot, notes }: { tz: string; esDown: boolean; workerOff: boolean; brokers: LiveBroker[];
  down: LiveApp[]; srvDown: Srv[]; hot: Alert[]; notes: Note[] }) {
  const [open, setOpen] = useState(false);
  const withDown = brokers.filter((b) => down.some((a) => a.broker_id === b.id));
  const count = (esDown ? 1 : 0) + (workerOff ? 1 : 0) + withDown.length + srvDown.length + hot.length;
  const parts = [esDown && "Elasticsearch is not answering", workerOff && "the monitoring engine is not running",
    down.length && `${down.length} stopped application${down.length > 1 ? "s" : ""} in ${withDown.length} broker${withDown.length > 1 ? "s" : ""}`,
    srvDown.length && `${srvDown.length} server${srvDown.length > 1 ? "s" : ""} not reporting`,
    hot.length && `${hot.length} server reading${hot.length > 1 ? "s" : ""} above the alert line`].filter(Boolean) as string[];
  return (
    <section className="mt-6 overflow-hidden rounded-[22px] border border-pm-border bg-pm-surface" data-testid="attention">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-4 px-5 py-4 text-left sm:px-6" data-testid="attention-toggle">
        <span className={`grid h-11 w-11 shrink-0 place-items-center rounded-full ${count ? "bg-pm-badbg text-pm-bad" : "bg-pm-okbg text-pm-ok"}`}>
          {count ? <AlertTriangle className="h-5 w-5" /> : <HeartPulse className="h-5 w-5" />}</span>
        <span className="min-w-0 flex-1">
          <span className="block font-display text-[21px] font-[650] tracking-[-0.01em] text-pm-text">{count ? "Action needed" : "Nothing needs attention"}</span>
          <span className="block text-[13.5px] text-pm-muted">{count ? parts.join(", ") + "." : "Every application is running and every server is within limits."}</span>
        </span>
        {count > 0 && <span className="rounded-full bg-pm-badbg px-2.5 py-0.5 text-[13px] font-bold text-pm-bad">{count}</span>}
        <ChevronDown className={`h-5 w-5 shrink-0 text-pm-muted transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-pm-border px-5 pb-5 sm:px-6" data-testid="attention-detail">
          <ul className="divide-y divide-pm-border">
            {esDown && <Row tone="bad" icon={<Database />} title="Elasticsearch is not answering" sub="Heartbeats and logs cannot be read until it is back." />}
            {workerOff && <Row tone="bad" icon={<HeartPulse />} title="The monitoring engine is not running" sub="Statuses are not being refreshed." />}
            {withDown.map((b) => {
              const mine = down.filter((a) => a.broker_id === b.id);
              const base = `/broker/${encodeURIComponent(b.code)}`;
              return (
                <Row key={b.id} tone="bad" icon={<HeartPulse />}
                  title={<><Link to={base} className="hover:underline">{b.name}</Link> <span className="font-normal text-pm-muted">— {mine.length} stopped (oldest <Elapsed since={mine[0].last_status_change_at} />)</span></>}
                  sub={<span className="mt-1.5 flex flex-wrap gap-1.5">{mine.map((a) => (
                    <Link key={a.id} to={`${base}/app/${a.id}`} className="rounded-md bg-pm-badbg px-2 py-0.5 text-[12px] font-semibold text-pm-bad hover:underline" title={`Last heartbeat ${fmtStamp(a.last_heartbeat_at, tz)}`}>{a.name}</Link>
                  ))}</span>} />
              );
            })}
            {srvDown.map((s) => <Row key={s.id} tone="bad" icon={<ServerOff />} title={<>{s.name} <span className="font-normal text-pm-muted">not reporting</span></>} sub="Prometheus cannot read this server." />)}
            {hot.map((x, i) => (
              <Row key={i} tone={x.level === "CRITICAL" ? "bad" : "warn"} icon={<Gauge />}
                title={<>{METRIC[x.metric] ?? x.metric}{x.item ? ` ${x.item}` : ""} at {x.value?.toFixed(0)}% <span className="font-normal text-pm-muted">on {x.server}</span></>}
                sub={<>{x.level === "CRITICAL" ? "Critical" : "Warning"} since {fmtStamp(x.since, tz)}</>} />
            ))}
          </ul>
          {notes.length > 0 && (
            <div className="mt-4 rounded-xl bg-pm-surface2 px-4 py-3" data-testid="recent-alert-mails">
              <div className="mb-1.5 flex items-baseline justify-between gap-3 text-[13px] font-semibold text-pm-text">Latest alert emails
                <Link to="/reports" className="text-pm-accent hover:underline">All emails</Link></div>
              <ul className="space-y-1">{notes.map((n) => {
                const m = mailTitle(n.subject);
                return (
                  <li key={n.id} className="flex items-start gap-2 text-[12.5px]">
                    <Mail className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${n.kind === "RESOLVED" || n.severity === "RECOVERED" ? "text-pm-ok" : "text-pm-bad"}`} />
                    <span className="min-w-0 flex-1 truncate text-pm-text">{m.title}<span className="text-pm-muted"> — {m.who}, {fmtStamp(n.created_at, tz)}</span></span>
                  </li>
                );
              })}</ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function Row({ tone, icon, title, sub }: { tone: "bad" | "warn"; icon: React.ReactNode; title: React.ReactNode; sub: React.ReactNode }) {
  return (
    <li className="flex items-start gap-3 py-3">
      <span className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full [&>svg]:h-4 [&>svg]:w-4 ${tone === "bad" ? "bg-pm-badbg text-pm-bad" : "bg-amber-500/15 text-amber-800 dark:text-amber-400"}`}>{icon}</span>
      <span className="min-w-0"><span className="block text-[14.5px] font-semibold text-pm-text">{title}</span><span className="block text-[12.5px] text-pm-muted">{sub}</span></span>
    </li>
  );
}
