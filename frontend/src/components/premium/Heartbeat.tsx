import { memo, type ReactNode } from "react";
import { useFlash } from "@/components/premium/motion";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import { fmtStamp, secondsSince, useNow } from "@/live/time";
import type { LiveApp, LiveBroker } from "@/live/types";
import type { StatusFilter } from "@/components/premium/FilterBar";

/* Heartbeat board: every application as a live "ticker" tile. The meter under each name fills from the last
   heartbeat towards the timeout, so a late heartbeat is visible before the application is marked stopped. */

const hmsCache = new Map<string, Intl.DateTimeFormat>();
export function hms(iso: string | null | undefined, tz: string) {
  if (!iso) return "—";
  let f = hmsCache.get(tz);
  if (!f) { f = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }); hmsCache.set(tz, f); }
  return f.format(new Date(iso));
}
export function span(s: number | null) {
  if (s === null) return "—";
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
  return `${d} d${h ? ` ${h} h` : ""}`;
}
const LABEL: Record<string, string> = { UP: "Running", DOWN: "Stopped", UNKNOWN: "Waiting", DISABLED: "Not monitored" };
export const statusLabel = (s: string) => LABEL[s] ?? s;
/** Long names like OrdersStatus_Update wrap after an underscore, not in the middle of a word. */
export function breakable(name: string) {
  const parts = name.split("_");
  return parts.map((p, i) => <span key={i}>{p}{i < parts.length - 1 && <>_<wbr /></>}</span>);
}

/** Elapsed since the last heartbeat against the timeout, ticking every second. */
export function BeatMeter({ app, compact }: { app: LiveApp; compact?: boolean }) {
  const now = useNow();
  const s = secondsSince(app.last_heartbeat_at, now);
  const limit = Math.max(app.timeout_seconds || 30, 1);
  if (app.status === "DOWN") {
    return (
      <div data-testid="beat-meter">
        <div className="hb-meter"><i className="hb-meter-bad" style={{ width: "100%" }} /></div>
        {!compact && <div className="mt-1.5 flex justify-between text-[12px] tabular-nums">
          <span className="font-semibold text-pm-bad">{s === null ? "Never received" : `Missing for ${span(s)}`}</span>
          <span className="text-pm-muted">limit {limit} s</span></div>}
      </div>
    );
  }
  if (app.status !== "UP" || s === null) {
    return <div data-testid="beat-meter"><div className="hb-meter hb-meter-idle" />{!compact && <div className="mt-1.5 text-[12px] text-pm-muted">{app.status === "DISABLED" ? "Monitoring is off" : "Waiting for the first heartbeat"}</div>}</div>;
  }
  const p = Math.min(s / limit, 1);
  const due = (app.expected_interval_seconds || 30) - s;
  return (
    <div data-testid="beat-meter">
      <div className="hb-meter"><i className={p > 0.8 ? "hb-meter-warn" : "hb-meter-ok"} style={{ width: `${Math.max(p * 100, 4)}%` }} /></div>
      {!compact && <div className="mt-1.5 flex justify-between text-[12px] tabular-nums">
        <span className="text-pm-text"><b className="font-semibold">{s} s</b> <span className="text-pm-muted">since last beat</span></span>
        <span className={due < 0 ? "font-semibold text-amber-700 dark:text-amber-400" : "text-pm-muted"}>{due >= 0 ? `next in ${due} s` : `late ${-due} s`}</span></div>}
    </div>
  );
}

export const AppTile = memo(function AppTile({ app, tz, code, broker }: { app: LiveApp; tz: string; code: string; broker?: string }) {
  const s = app.status;
  const tone = s === "UP" ? "ok" : s === "DOWN" ? "bad" : "unk";
  const old = app.last_heartbeat_at && (secondsSince(app.last_heartbeat_at) ?? 0) > 86400;
  const flash = useFlash(s);
  return (
    <Link to={`/broker/${encodeURIComponent(code)}/app/${app.id}`} data-testid={`app-card-${app.name}`} data-status={s} title="Open history"
      className={`hb-tile hb-tile-${tone} group ${flash ? (s === "DOWN" ? "ma-flash-bad" : "ma-flash-ok") : ""}`}>
      <div className="flex items-center justify-between gap-2">
        <span className={`hb-state hb-state-${tone}`}><span className={`hb-pulse hb-pulse-${tone}`} aria-hidden />{statusLabel(s)}</span>
        <span className="truncate text-[12px] text-pm-muted">{broker ? <b className="font-semibold text-pm-accent">{broker}</b> : app.host}</span>
      </div>
      <div className="mt-3 min-h-[44px] text-[16px] font-bold leading-snug text-pm-text [overflow-wrap:anywhere]">{breakable(app.name)}</div>
      <div className="mt-3"><BeatMeter app={app} /></div>
      <dl className="mt-3 grid grid-cols-2 gap-2 text-[12px]">
        <div className="rounded-lg bg-pm-surface2 px-2.5 py-1.5" title={fmtStamp(app.last_heartbeat_at, tz)}>
          <dt className="text-pm-muted">Last beat</dt>
          <dd className="truncate font-semibold tabular-nums text-pm-text">{!app.last_heartbeat_at ? "never" : old ? fmtStamp(app.last_heartbeat_at, tz).replace(/:\d\d [A-Z/a-z_]+$/, "") : hms(app.last_heartbeat_at, tz)}</dd>
        </div>
        <div className="rounded-lg bg-pm-surface2 px-2.5 py-1.5">
          <dt className="text-pm-muted">Monitoring</dt>
          <dd className={`font-semibold ${app.monitoring === "Active" ? "text-pm-text" : "text-amber-700 dark:text-amber-400"}`}>{app.monitoring === "Active" ? `every ${app.expected_interval_seconds} s` : app.monitoring}</dd>
        </div>
      </dl>
    </Link>
  );
});

/** Live board header: ring of running/total, the filter segments with counts and the last heartbeat. */
export function HeartbeatBand({ total, up, down, unknown, last, status, onStatus, every, limit, extra }: {
  total: number; up: number; down: number; unknown: number; last: string | null; status: StatusFilter;
  onStatus: (s: StatusFilter) => void; every: number; limit: number; extra?: ReactNode }) {
  const now = useNow();
  const ago = secondsSince(last, now);
  const r = 34, c = 2 * Math.PI * r, part = total ? up / total : 0;
  const seg: [StatusFilter, string, number, string][] = [["ALL", "All", total, ""], ["UP", "Running", up, "ok"], ["DOWN", "Stopped", down, "bad"]];
  if (unknown) seg.push(["UNKNOWN", "Waiting", unknown, "unk"]);
  return (
    <section className="ma-deck relative mb-6 overflow-hidden rounded-[26px] p-5 sm:p-6" data-testid="hb-band">
      <div className="relative flex flex-wrap items-center gap-x-8 gap-y-5">
        <div className="flex items-center gap-4">
          <svg width="84" height="84" viewBox="0 0 84 84" aria-hidden className="shrink-0 -rotate-90">
            <circle cx="42" cy="42" r={r} fill="none" stroke="var(--dk-track)" strokeWidth="9" />
            <circle cx="42" cy="42" r={r} fill="none" stroke={down ? "var(--dk-bad)" : "var(--dk-ok)"} strokeOpacity={down ? 0.35 : 1} strokeWidth="9" />
            <circle cx="42" cy="42" r={r} fill="none" stroke="var(--dk-ok)" strokeWidth="9" strokeLinecap="round" strokeDasharray={`${c * part} ${c}`} style={{ transition: "stroke-dasharray .6s" }} />
          </svg>
          <div>
            <div className="font-display text-[34px] font-extrabold leading-none tabular-nums" style={{ color: "var(--dk-text)" }}>{up}<span className="text-[20px] font-bold" style={{ color: "var(--dk-muted)" }}> / {total}</span></div>
            <div className="mt-1 text-[13px] font-semibold" style={{ color: "var(--dk-soft)" }}>{down ? `${down} stopped` : total ? "all running" : "no applications yet"}</div>
          </div>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Show">
          {seg.map(([id, label, n, tone]) => (
            <button key={id} type="button" onClick={() => onStatus(status === id && id !== "ALL" ? "ALL" : id)} aria-pressed={status === id}
              data-testid={`seg-${id}`} className={`hb-seg ${status === id ? "hb-seg-on" : ""}`}>
              {tone && <i className={`ma-dot ma-dot-${tone === "ok" ? "up" : tone === "bad" ? "down" : "unk"} !h-2.5 !w-2.5`} />}
              {label}<b className="tabular-nums">{n}</b>
            </button>
          ))}
        </div>
        <div className="ml-auto text-right">
          <div className="text-[12.5px]" style={{ color: "var(--dk-muted)" }}>Last heartbeat</div>
          <div className="font-display text-[22px] font-bold tabular-nums" style={{ color: "var(--dk-text)" }}>{ago === null ? "never" : `${span(ago)} ago`}</div>
          <div className="text-[12px]" style={{ color: "var(--dk-muted)" }}>expected every {every} s · stopped after {limit} s</div>
        </div>
        {extra}
      </div>
    </section>
  );
}

/** One broker on the all-brokers board: its applications as a heat map of live cells. */
export const BrokerBoard = memo(function BrokerBoard({ b, apps, tz }: { b: LiveBroker; apps: LiveApp[]; tz: string }) {
  const now = useNow();
  const sorted = [...apps].sort((x, y) => (x.status === y.status ? x.name.localeCompare(y.name) : x.status === "DOWN" ? -1 : y.status === "DOWN" ? 1 : x.status === "UP" ? -1 : 1));
  const pct = b.total ? Math.round((b.up / b.total) * 100) : 0;
  return (
    <section className="pm-card overflow-hidden" data-testid={`broker-card-${b.code}`}>
      <Link to={`/broker/${encodeURIComponent(b.code)}/heartbeat`} className="group flex items-center gap-4 border-b border-pm-border px-5 py-4 hover:bg-pm-surface2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2"><span className="truncate text-[17px] font-bold text-pm-text">{b.name}</span>
            <ArrowUpRight className="h-4 w-4 shrink-0 text-pm-accent opacity-0 transition group-hover:opacity-100" /></div>
          <div className="text-[12.5px] text-pm-muted">{b.total ? <><b className={b.down ? "text-pm-bad" : "text-pm-ok"}>{b.up} of {b.total}</b> running{b.down ? ` · ${b.down} stopped` : ""}</> : "No applications yet"}</div>
        </div>
        <div className="w-28 shrink-0">
          <div className="hb-meter"><i className={b.down ? "hb-meter-mixed" : "hb-meter-ok"} style={{ width: `${pct}%` }} /></div>
          <div className="mt-1 text-right text-[11.5px] tabular-nums text-pm-muted">{pct}% running</div>
        </div>
      </Link>
      <div className="grid grid-cols-2 content-start gap-2 p-3">
        {sorted.map((a) => {
          const tone = a.status === "UP" ? "ok" : a.status === "DOWN" ? "bad" : "unk";
          const s = secondsSince(a.last_heartbeat_at, now);
          return (
            <Link key={a.id} to={`/broker/${encodeURIComponent(b.code)}/app/${a.id}`} className={`hb-cell hb-cell-${tone}`} data-testid={`cell-${b.code}-${a.name}`}
              title={`${a.name} — ${statusLabel(a.status)}${a.last_heartbeat_at ? `, last heartbeat ${fmtStamp(a.last_heartbeat_at, tz)}` : ""}`}>
              <span className="block truncate text-[12.5px] font-bold">{a.name}</span>
              <span className="block truncate text-[11.5px] tabular-nums opacity-80">{a.status === "UP" ? `beat ${s ?? "—"} s ago` : a.status === "DOWN" ? (s === null ? "never received" : `stopped ${span(s)}`) : statusLabel(a.status)}</span>
            </Link>
          );
        })}
        {!sorted.length && <div className="col-span-full py-6 text-center text-[13px] text-pm-muted">Applications appear here as soon as their logs arrive.</div>}
      </div>
    </section>
  );
});
