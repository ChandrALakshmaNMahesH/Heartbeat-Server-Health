import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, Clock, FileText, Heart, History, Loader2 } from "lucide-react";
import { StatTile } from "@/components/premium/StatTile";
import { useFetch } from "@/hooks/useApi";
import { useLive } from "@/layouts/PremiumLayout";
import { Elapsed, fmtStamp } from "@/live/time";

interface Activity {
  application: { id: number; name: string; broker: string; broker_code: string };
  days: number; interval: "1h" | "1d"; timezone: string; from: string; to: string;
  totals: { logs: number; heartbeats: number; periods: number; periods_with_heartbeats: number; periods_with_logs: number };
  first_seen_at: string | null; last_log_at: string | null; last_heartbeat_at: string | null;
  levels: { level: string; count: number }[];
  timeline: { start: string; logs: number; heartbeats: number }[];
  recent_logs: LogLine[];
  recent_heartbeats: LogLine[];
}
interface LogLine { time: string | null; level: string | null; message: string | null; heartbeat: boolean }

const RANGES = [{ d: 1, l: "24 hours" }, { d: 7, l: "7 days" }, { d: 30, l: "30 days" }, { d: 90, l: "90 days" }];
const STATUS_TXT: Record<string, [string, string]> = {
  UP: ["Running", "bg-pm-okbg text-pm-ok"], DOWN: ["Stopped", "bg-pm-bad text-white"],
  UNKNOWN: ["UNKNOWN", "bg-pm-unkbg text-pm-unk"], DISABLED: ["MONITORING OFF", "bg-pm-unkbg text-pm-unk"],
};

/** What the application did in the past, read from Elasticsearch: when it ran, heartbeats, errors, its logs. */
export default function AppHistoryPage() {
  const { code = "", id = "" } = useParams();
  const { apps, brokers, tz } = useLive();
  const [days, setDays] = useState(7);
  const [hideHb, setHideHb] = useState(true);
  const live = apps.find((a) => String(a.id) === id);
  const broker = brokers.find((b) => b.code === decodeURIComponent(code));
  const { data, loading, error } = useFetch<Activity>(`/applications/${id}/activity`, { days });
  const errors = data?.levels.filter((l) => /err|fatal|crit/i.test(l.level)).reduce((n, l) => n + l.count, 0) ?? 0;
  const logs = useMemo(() => {
    const all = [...(data?.recent_logs || []), ...(hideHb ? [] : data?.recent_heartbeats || [])];
    return all.sort((a, b) => (b.time || "").localeCompare(a.time || ""));
  }, [data, hideHb]);
  const st = live ? STATUS_TXT[live.status] : null;

  return (
    <div className="mx-auto max-w-[1400px]">
      <Link to={`/broker/${code}/heartbeat`} className="mb-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-pm-muted hover:text-pm-accent">
        <ArrowLeft className="h-4 w-4" />{broker?.name || decodeURIComponent(code)} dashboard
      </Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">{live?.name || data?.application.name || "Application"}
            <span className="font-medium text-pm-accent"> / history</span></h1>
          <p className="mt-1 text-[13.5px] text-pm-muted">Read from the existing logs in Elasticsearch — including the time before this platform was installed.</p>
        </div>
        <div className="flex items-center gap-3">
          {st && <span className={`rounded-lg px-3 py-1.5 text-[12.5px] font-extrabold tracking-wide ${st[1]}`}>{st[0]} now</span>}
          <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Time range">
            {RANGES.map((r) => (
              <button key={r.d} onClick={() => setDays(r.d)} aria-pressed={days === r.d}
                className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${days === r.d ? "bg-pm-accent text-white" : "text-pm-muted hover:text-pm-text"}`}>{r.l}</button>
            ))}
          </div>
        </div>
      </div>

      {error ? <div className="pm-card p-10 text-center text-pm-bad">{error}</div> : !data ? (
        <div className="pm-card flex items-center justify-center gap-2 p-16 text-pm-muted" aria-busy="true"><Loader2 className="h-5 w-5 animate-spin" />Reading Elasticsearch…</div>
      ) : (
        <div className={loading ? "opacity-60 transition" : "transition"}>
          <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 xl:grid-cols-5">
            <StatTile icon={<Heart />} value={data.totals.heartbeats.toLocaleString("en-IN")} label={`Heartbeats (${RANGES.find((r) => r.d === days)?.l})`} tone="ok" />
            <StatTile icon={<FileText />} value={data.totals.logs.toLocaleString("en-IN")} label="Log lines" />
            <StatTile icon={<AlertTriangle />} value={errors.toLocaleString("en-IN")} label="Errors" tone={errors ? "bad" : "unk"} />
            <StatTile icon={<Clock />} value={<span className="text-[17px] sm:text-[19px]"><Elapsed since={data.last_heartbeat_at} /></span>} label="Last heartbeat" />
            <StatTile icon={<History />} value={<span className="text-[15px] sm:text-[17px]">{data.first_seen_at ? fmtStamp(data.first_seen_at, tz).replace(/,? \d\d:\d\d:\d\d.*/, "") : "—"}</span>} label="First seen in logs" />
          </div>

          <section className="pm-card mb-6 p-5 sm:p-6">
            <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-[18px] font-bold text-pm-text">When it ran</h2>
              <span className="text-[12.5px] text-pm-muted">One bar per {data.interval === "1h" ? "hour" : "day"} · {data.totals.periods_with_heartbeats} of {data.totals.periods} with heartbeats</span>
            </div>
            <div className="mb-3 flex gap-4 text-[12px] text-pm-muted">
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-pm-ok" />heartbeats</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-pm-unk" />logs, no heartbeat</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border border-pm-border" />nothing logged</span>
            </div>
            <Timeline data={data} tz={tz} />
          </section>

          <section className="pm-card p-5 sm:p-6">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[18px] font-bold text-pm-text">Latest log lines</h2>
              <label className="flex cursor-pointer items-center gap-2 text-[13px] text-pm-muted">
                <input type="checkbox" checked={hideHb} onChange={(e) => setHideHb(e.target.checked)} className="h-4 w-4" />Hide heartbeat lines
              </label>
            </div>
            {!logs.length ? <div className="py-8 text-center text-[13.5px] text-pm-muted">{data.recent_heartbeats.length ? "Only heartbeat lines in this period — untick to show them." : "No logs in this period."}</div> : (
              <ul className="divide-y divide-pm-border">
                {logs.map((l, i) => {
                  const err = /err|fatal|crit/i.test(l.level || "");
                  return (
                    <li key={i} className="flex flex-col gap-1 py-2.5 sm:flex-row sm:gap-4">
                      <span className="shrink-0 font-mono text-[12px] tabular-nums text-pm-muted sm:w-[170px]">{fmtStamp(l.time, tz)}</span>
                      <span className={`w-fit shrink-0 rounded-md px-2 py-0.5 text-[11px] font-bold ${err ? "bg-pm-badbg text-pm-bad" : l.heartbeat ? "bg-pm-okbg text-pm-ok" : "bg-pm-surface2 text-pm-muted"}`}>{l.level || "log"}</span>
                      <span className="min-w-0 break-words font-mono text-[12.5px] text-pm-text">{l.message || "—"}</span>
                    </li>
                  );
                })}
              </ul>
            )}
            <p className="mt-3 text-[12px] text-pm-muted">The latest 50 log lines of the selected period that are not heartbeats{hideHb ? "" : ", plus the latest 10 heartbeats"}.</p>
          </section>
        </div>
      )}
    </div>
  );
}

function Timeline({ data, tz }: { data: Activity; tz: string }) {
  // square-root scale: a busy hour does not flatten every other bar
  const max = Math.sqrt(Math.max(1, ...data.timeline.map((b) => b.heartbeats || (b.logs ? 1 : 0))));
  const n = data.timeline.length;
  const tickEvery = Math.max(1, Math.round(n / 7));
  const label = (iso: string) => {
    const s = fmtStamp(iso, tz);
    return data.interval === "1d" ? s.replace(/,? \d\d:\d\d:\d\d.*/, "") : s.replace(/:\d\d [A-Z].*$/, "");
  };
  return (
    <div>
      <div className="flex h-36 items-end gap-px rounded-xl bg-pm-surface2 p-2" role="img" aria-label="Heartbeats per period">
        {data.timeline.map((b) => {
          const v = b.heartbeats || (b.logs ? 1 : 0);
          const h = v ? Math.max(8, Math.round((Math.sqrt(v) / max) * 100)) : 0;
          return (
            <div key={b.start} className="group relative flex h-full flex-1 items-end" title={`${label(b.start)} — ${b.heartbeats} heartbeats, ${b.logs} log lines`}>
              <div className={`w-full rounded-t-sm ${b.heartbeats ? "bg-pm-ok" : b.logs ? "bg-pm-unk" : "bg-transparent"}`} style={{ height: `${h}%` }} />
            </div>
          );
        })}
      </div>
      <div className="mt-1.5 flex justify-between text-[11px] text-pm-muted">
        {data.timeline.filter((_, i) => i % tickEvery === 0).map((b) => <span key={b.start}>{label(b.start)}</span>)}
      </div>
    </div>
  );
}
