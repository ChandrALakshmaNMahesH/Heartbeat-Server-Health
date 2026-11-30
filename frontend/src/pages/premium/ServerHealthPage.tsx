import { AskAccess } from "@/components/premium/Requests";
import { memo, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, ArrowDown, ArrowUp, Check, CheckCircle2, ChevronDown, ChevronsDownUp, ChevronsUpDown, Clock, Pencil, X, Cpu, Gauge, HardDrive, Loader2, MemoryStick, Network, Server, ServerCog } from "lucide-react";
import { StatTile } from "@/components/premium/StatTile";
import { BrokerTabs } from "@/components/premium/BrokerTabs";
import { LineChart } from "@/components/premium/LineChart";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { api } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtStamp } from "@/live/time";

type Pt = [number, number | null];
interface Disk { name: string; size_bytes: number; free_bytes: number | null; used_bytes: number | null; used_pct: number | null; busy_pct: number | null }
interface ServerData {
  id: string; kind: "windows" | "linux"; name: string; host_name: string | null; os: string | null; up: boolean;
  cpu_pct: number | null; cores: number | null; cpu_user_pct: number | null; cpu_system_pct: number | null;
  queue: number | null; queue_label: string;
  memory: { total_bytes: number | null; used_bytes: number | null; available_bytes: number | null; cached_bytes: number | null; used_pct: number | null };
  swap: { label: string; total_bytes: number | null; used_bytes: number | null; used_pct: number | null };
  storage: { total_bytes: number | null; free_bytes: number | null; used_bytes: number | null; used_pct: number | null };
  disks: Disk[]; disk_busy_pct: number | null; iops: { read: number | null; write: number | null };
  network: { in_bytes_per_s: number | null; out_bytes_per_s: number | null };
  disk_io: { read_bytes_per_s: number | null; write_bytes_per_s: number | null };
  tcp_connections: number | null; threads: number | null; processes: number | null;
  network_errors_1h: number | null; link_speed_bytes: number | null; uptime_seconds: number | null;
  series: { cpu: Pt[]; memory: Pt[]; net_in: Pt[]; net_out: Pt[]; disk_read: Pt[]; disk_write: Pt[] };
}
interface Resp { range: string; servers: ServerData[]; to?: number }

const RANGES = [["1h", "1 hour"], ["6h", "6 hours"], ["24h", "24 hours"], ["7d", "7 days"]] as const;
const lvl = (p: number | null | undefined, warn = 75, bad = 90) => (p == null ? "unk" : p >= bad ? "bad" : p >= warn ? "warn" : "ok");
const TXT = { ok: "text-pm-ok", warn: "text-amber-700 dark:text-amber-400", bad: "text-pm-bad", unk: "text-pm-unk" };
const BG = { ok: "bg-pm-ok", warn: "bg-amber-500", bad: "bg-pm-bad", unk: "bg-pm-unk" };

export const bytes = (b: number | null | undefined) => {
  if (b == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0, v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
};
const bits = (B: number | null | undefined) => {
  if (B == null) return "—";
  const b = B * 8;
  return b >= 1e9 ? `${(b / 1e9).toFixed(2)} Gb/s` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} Mb/s` : b >= 1e3 ? `${(b / 1e3).toFixed(0)} kb/s` : `${b.toFixed(0)} b/s`;
};
const perSec = (B: number | null | undefined) => (B == null ? "—" : `${bytes(B)}/s`);
const pct = (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(v >= 10 ? 0 : 1)}%`);
const num = (v: number | null | undefined, d = 0) => (v == null ? "—" : v.toLocaleString("en-IN", { maximumFractionDigits: d }));
function uptime(s: number | null) {
  if (s == null) return "—";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}

// Server panels start minimised; the ones a viewer expands are remembered in this browser.
const EKEY = "pm.servers.expanded";
function loadExpanded(): Record<string, boolean> {
  try { return JSON.parse(localStorage.getItem(EKEY) || "{}"); } catch { return {}; }
}
function saveExpanded(v: Record<string, boolean>) {
  try { localStorage.setItem(EKEY, JSON.stringify(v)); } catch { /* not remembered in private windows */ }
}

/** Server Health of one broker: every metric Prometheus has for the servers linked to it. */
export default function ServerHealthPage() {
  const { can } = useAuth();
  return can("server_health.read") ? <ServerHealthPageInner /> : <AskAccess grant="server_health" what="Server Health" />;
}

function ServerHealthPageInner() {
  const { code = "" } = useParams();
  const { brokers, ready } = useLive();
  const { can } = useAuth();
  const [range, setRange] = useState("1h");
  const b = brokers.find((x) => x.code === decodeURIComponent(code));
  const f = useFetch<Resp>(b ? `/brokers/${b.id}/server-health` : null, { range }, 15_000);
  if (!b) return !ready ? <div className="py-20 text-center text-pm-muted">Loading…</div> : <div className="pm-card mx-auto max-w-lg p-10 text-center text-pm-muted">Broker not found.</div>;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6">
        <div className="mb-1 text-[12.5px] text-pm-muted"><Link to="/" className="hover:text-pm-accent">Overview</Link> / <Link to={`/broker/${encodeURIComponent(b.code)}`} className="hover:text-pm-accent">{b.name}</Link> / Server Health</div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">{b.name} Monitoring <span className="font-medium text-pm-accent">/ Server Health</span></h1>
          <BrokerTabs broker={b} />
        </div>
      </div>
      <ServerHealthBody {...f} range={range} setRange={setRange} empty={
        <div className="pm-card flex flex-col items-center px-6 py-14 text-center">
          <ServerCog className="mb-3 h-10 w-10 text-pm-accent" />
          <div className="text-[17px] font-bold text-pm-text">No servers linked to {b.name} yet</div>
          <p className="mt-1 max-w-md text-[13.5px] text-pm-muted">Servers are read from Prometheus. An administrator chooses which servers belong to this broker.</p>
          {can("settings.manage") && <Link to="/servers/setup" className="mt-4 font-semibold text-pm-accent" data-testid="go-setup">Open Server Health Setup →</Link>}
        </div>} />
    </div>
  );
}

export interface ServerResp extends Resp { unlinked?: number }
type WithBroker = ServerData & { broker_code?: string | null };

/** Summary boxes, time range, minimise/expand and the server panels. With `brokers`, panels are grouped by broker. */
export function ServerHealthBody({ data, error, loading, reload, range, setRange, empty, brokers }: {
  data: ServerResp | null; error: string | null; loading: boolean; reload: (silent?: boolean) => unknown;
  range: string; setRange: (r: string) => void; empty: React.ReactNode; brokers?: { code: string; name: string }[];
}) {
  const { tz } = useLive();
  const { can } = useAuth();
  const [expanded, setExpanded] = useState<Record<string, boolean>>(loadExpanded);
  const setE = (next: Record<string, boolean>) => { setExpanded(next); saveExpanded(next); };
  if (!data && !error) return <div className="pm-card flex items-center justify-center gap-2 p-16 text-pm-muted"><Loader2 className="h-5 w-5 animate-spin" />Reading Prometheus…</div>;
  if (error && !data) return <div className="pm-card p-10 text-center"><div className="font-semibold text-pm-bad">{error}</div><p className="mt-1 text-[13px] text-pm-muted">Heartbeat monitoring is not affected.</p></div>;
  const servers = (data?.servers ?? []) as WithBroker[];
  if (!servers.length) return <>{empty}</>;
  const up = servers.filter((s) => s.up).length;
  const attention = servers.filter((s) => s.up && [s.cpu_pct, s.memory.used_pct, ...s.disks.map((d) => d.used_pct)].some((v) => v != null && v >= 90)).length;
  const card = (s: WithBroker) => (
    <ServerCard key={s.id} s={s} tz={tz} open={!!expanded[s.id]} canEdit={can("settings.manage")} onRenamed={() => void reload(true)}
      onToggle={() => setE({ ...expanded, [s.id]: !expanded[s.id] })} />
  );
  let body: React.ReactNode = <div className="space-y-4">{servers.map((s) => card(s))}</div>;
  if (brokers) {
    const groups = [...brokers.map((b) => ({ key: b.code, title: b.name, code: b.code as string | null, items: servers.filter((s) => s.broker_code?.toUpperCase() === b.code.toUpperCase()) })),
      { key: "_none", title: "Not linked to a broker", code: null, items: servers.filter((s) => !s.broker_code || !brokers.some((b) => b.code.toUpperCase() === s.broker_code!.toUpperCase())) }]
      .filter((g) => g.items.length);
    body = (
      <div className="space-y-7">
        {groups.map((g) => (
          <section key={g.key} data-testid={`group-${g.key}`}>
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="flex items-center gap-2 text-[17px] font-bold text-pm-text">{g.title}<span className="rounded-md bg-pm-surface2 px-2 py-0.5 text-[12px] font-semibold text-pm-muted">{g.items.length} server{g.items.length === 1 ? "" : "s"}</span></h2>
              {g.code ? <Link to={`/broker/${encodeURIComponent(g.code)}/servers`} className="text-[13px] font-semibold text-pm-accent">Open {g.title} Server Health →</Link>
                : can("settings.manage") && <Link to="/servers/setup" className="text-[13px] font-semibold text-pm-accent">Link in Server Health Setup →</Link>}
            </div>
            <div className="space-y-4">{g.items.map((s) => card(s))}</div>
          </section>
        ))}
      </div>
    );
  }
  return (
    <>
      <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatTile icon={<Server />} value={servers.length} label="Servers" />
        <StatTile icon={<CheckCircle2 />} value={up} label="UP" tone="ok" />
        <StatTile icon={<AlertTriangle />} value={servers.length - up} label="DOWN" tone={servers.length - up ? "bad" : "unk"} />
        <StatTile icon={<Gauge />} value={attention} label="Over 90% (CPU, RAM or disk)" tone={attention ? "bad" : "unk"} />
      </div>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Time range">
          {RANGES.map(([k, l]) => (
            <button key={k} onClick={() => setRange(k)} aria-pressed={range === k} data-testid={`range-${k}`}
              className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${range === k ? "bg-pm-accent text-white" : "text-pm-muted hover:text-pm-text"}`}>{l}</button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className={`text-[12.5px] text-pm-muted ${loading ? "opacity-60" : ""}`}>From Prometheus · updated {data?.to ? fmtStamp(new Date(data.to * 1000).toISOString(), tz) : "—"} · refreshes every 15 s</span>
          <div className="flex rounded-xl bg-pm-surface2 p-1">
            <button onClick={() => setE({})} data-testid="collapse-all"
              className="flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12.5px] font-semibold text-pm-muted hover:text-pm-text"><ChevronsDownUp className="h-4 w-4" />Minimise all</button>
            <button onClick={() => setE(Object.fromEntries(servers.map((x) => [x.id, true])))} data-testid="expand-all"
              className="flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12.5px] font-semibold text-pm-muted hover:text-pm-text"><ChevronsUpDown className="h-4 w-4" />Expand all</button>
          </div>
        </div>
      </div>
      {body}
    </>
  );
}

const ServerCard = memo(function ServerCard({ s, tz, open, onToggle, canEdit, onRenamed }: {
  s: ServerData; tz: string; open: boolean; onToggle: () => void; canEdit: boolean; onRenamed: () => void;
}) {
  const bootAt = s.uptime_seconds != null ? new Date(Date.now() - s.uptime_seconds * 1000).toISOString() : null;
  return (
    <section className="pm-card overflow-hidden" data-testid={`server-${s.host_name || s.name}`} data-up={s.up} data-open={open}>
      <div className={`h-1 ${s.up ? "bg-pm-ok" : "bg-pm-bad"}`} />
      <div className={open ? "p-4 sm:p-6" : "px-4 py-3 sm:px-6"}>
        <div className={`flex flex-wrap items-center justify-between gap-3 ${open ? "mb-5" : ""}`}>
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <div className={`flex shrink-0 items-center justify-center rounded-2xl ${open ? "h-12 w-12" : "h-10 w-10"} ${s.up ? "bg-pm-okbg text-pm-ok" : "bg-pm-badbg text-pm-bad"}`}><Server className={open ? "h-6 w-6" : "h-5 w-5"} /></div>
            <div className="min-w-0">
              <ServerName s={s} canEdit={canEdit} onRenamed={onRenamed} />
              {open && <div className="text-[12.5px] text-pm-muted">{[s.os, s.cores ? `${s.cores} cores` : null, s.memory.total_bytes ? `${bytes(s.memory.total_bytes)} RAM` : null, s.storage.total_bytes ? `${bytes(s.storage.total_bytes)} storage` : null].filter(Boolean).join(" · ")}</div>}
            </div>
          </div>
          {!open && (
            <div className="flex flex-wrap items-center gap-2" data-testid="mini-stats">
              {([["CPU", s.cpu_pct, 75], ["RAM", s.memory.used_pct, 75], ["Storage", s.storage.used_pct, 80]] as const).map(([k, v, w]) => (
                <span key={k} className="grid w-[104px] gap-1 text-[12px] text-pm-muted">
                  <span className="flex justify-between">{k}<b className={`tabular-nums ${TXT[lvl(v, w, 90)]}`}>{pct(v)}</b></span>
                  <span className="h-1.5 overflow-hidden rounded-full bg-pm-surface2"><i className={`block h-full rounded-full bg-current ${TXT[lvl(v, w, 90)]}`} style={{ width: `${Math.min(100, v ?? 0)}%` }} /></span>
                </span>
              ))}
              {s.disks.filter((d) => (d.used_pct ?? 0) >= 90).map((d) => <span key={d.name} className="rounded-lg bg-pm-badbg px-2.5 py-1 text-[12px] font-semibold text-pm-bad">{d.name} {pct(d.used_pct)}</span>)}
            </div>
          )}
          <div className="flex items-center gap-3">
            {open && <span className="flex items-center gap-1.5 text-[12.5px] text-pm-muted" title={bootAt ? `Last boot ${fmtStamp(bootAt, tz)}` : undefined}><Clock className="h-4 w-4" />Up {uptime(s.uptime_seconds)}</span>}
            <span className={`rounded-lg px-3 py-1.5 text-[12.5px] font-extrabold tracking-wide ${s.up ? "bg-pm-okbg text-pm-ok" : "bg-pm-badbg text-pm-bad"}`}>{s.up ? "SERVER UP" : "SERVER DOWN"}</span>
            <button onClick={onToggle} aria-expanded={open} data-testid="toggle-server" title={open ? "Minimise" : "Maximise"}
              className="flex h-9 w-9 items-center justify-center rounded-xl bg-pm-surface2 text-pm-muted transition hover:text-pm-text">
              <ChevronDown className={`h-5 w-5 transition-transform ${open ? "rotate-180" : ""}`} />
            </button>
          </div>
        </div>
        {open && <>
        {!s.up && <div className="mb-4 rounded-xl bg-pm-badbg px-4 py-2.5 text-[13px] font-semibold text-pm-bad">Prometheus cannot reach this server's exporter. Values below are the last ones received.</div>}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Ring icon={<Cpu />} label="CPU" value={s.cpu_pct} lines={[`User ${pct(s.cpu_user_pct)} · System ${pct(s.cpu_system_pct)}`, `${s.queue_label}: ${num(s.queue, 2)}`]} />
          <Ring icon={<MemoryStick />} label="Memory (RAM)" value={s.memory.used_pct} lines={[`${bytes(s.memory.used_bytes)} used of ${bytes(s.memory.total_bytes)}`, `${bytes(s.memory.available_bytes)} available`]} />
          <Ring icon={<HardDrive />} label="Storage" value={s.storage.used_pct} warn={80} lines={[`${bytes(s.storage.used_bytes)} used of ${bytes(s.storage.total_bytes)}`, `${bytes(s.storage.free_bytes)} free`]} />
          <Ring icon={<MemoryStick />} label={s.swap.label} value={s.swap.used_pct} lines={[s.swap.total_bytes ? `${bytes(s.swap.used_bytes)} used of ${bytes(s.swap.total_bytes)}` : "Not configured", ""]} />
        </div>

        <div className="mt-5 grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Panel title="CPU usage" now={pct(s.cpu_pct)}><LineChart label="CPU %" tz={tz} max={100} fmt={(v) => `${Math.round(v)}%`} tipFmt={(v) => `${v.toFixed(1)}%`} series={[{ name: "CPU", cls: "text-pm-accent", points: s.series.cpu }]} /></Panel>
          <Panel title="Memory usage" now={pct(s.memory.used_pct)}><LineChart label="Memory %" tz={tz} max={100} fmt={(v) => `${Math.round(v)}%`} tipFmt={(v) => `${v.toFixed(1)}%`} series={[{ name: "Memory", cls: "text-violet-500", points: s.series.memory }]} /></Panel>
          <Panel title="Network" now={<><ArrowDown className="inline h-3.5 w-3.5 text-pm-ok" />{bits(s.network.in_bytes_per_s)} <ArrowUp className="ml-1 inline h-3.5 w-3.5 text-pm-accent" />{bits(s.network.out_bytes_per_s)}</>}>
            <LineChart label="Network" tz={tz} fmt={(v) => bits(v).replace(/\.\d+ /, " ")} tipFmt={bits} series={[{ name: "In", cls: "text-pm-ok", points: s.series.net_in }, { name: "Out", cls: "text-pm-accent", points: s.series.net_out }]} />
          </Panel>
          <Panel title="Disk activity" now={<>R {perSec(s.disk_io.read_bytes_per_s)} · W {perSec(s.disk_io.write_bytes_per_s)}</>}>
            <LineChart label="Disk activity" tz={tz} fmt={(v) => perSec(v).replace(/\.\d+ /, " ")} tipFmt={perSec} series={[{ name: "Read", cls: "text-amber-700 dark:text-amber-400", points: s.series.disk_read }, { name: "Write", cls: "text-pink-500", points: s.series.disk_write }]} />
          </Panel>
        </div>

        <Patterns id={s.id} tz={tz} />

        <div className="mt-5 grid grid-cols-1 gap-4 xl:grid-cols-[1.4fr,1fr]">
          <div className="rounded-xl border border-pm-border">
            <div className="flex items-center gap-2 border-b border-pm-border px-4 py-2.5 text-[13.5px] font-bold text-pm-text"><HardDrive className="h-4 w-4 text-pm-muted" />Drives</div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[480px] text-[12.5px]">
                <thead><tr className="text-left text-pm-muted">{["Drive", "Used", "", "Used", "Free", "Total", "Busy"].map((h, i) => <th key={i} className="px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
                <tbody>
                  {s.disks.map((d) => {
                    const l = lvl(d.used_pct, 80, 90);
                    return (
                      <tr key={d.name} className="border-t border-pm-border" data-testid={`disk-${d.name}`}>
                        <td className="px-3 py-2 font-mono font-semibold text-pm-text">{d.name}</td>
                        <td className="w-[30%] px-3 py-2"><div className="h-2 overflow-hidden rounded-full bg-pm-surface2"><div className={`h-full rounded-full ${BG[l]}`} style={{ width: `${Math.min(100, d.used_pct ?? 0)}%` }} /></div></td>
                        <td className={`px-1 py-2 text-right font-bold tabular-nums ${TXT[l]}`}>{pct(d.used_pct)}</td>
                        <td className="px-3 py-2 tabular-nums text-pm-text">{bytes(d.used_bytes)}</td>
                        <td className="px-3 py-2 tabular-nums text-pm-text">{bytes(d.free_bytes)}</td>
                        <td className="px-3 py-2 tabular-nums text-pm-muted">{bytes(d.size_bytes)}</td>
                        <td className="px-3 py-2 tabular-nums text-pm-muted">{pct(d.busy_pct)}</td>
                      </tr>
                    );
                  })}
                  {!s.disks.length && <tr><td colSpan={7} className="px-3 py-4 text-center text-pm-muted">No drive data</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
          <div className="rounded-xl border border-pm-border">
            <div className="flex items-center gap-2 border-b border-pm-border px-4 py-2.5 text-[13.5px] font-bold text-pm-text"><Network className="h-4 w-4 text-pm-muted" />Details</div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 p-4 text-[12.5px]">
              {([
                ["Available RAM", bytes(s.memory.available_bytes)], ["Cached RAM", bytes(s.memory.cached_bytes)],
                ["Processes", num(s.processes)], ["Threads", num(s.threads)],
                ["TCP connections", num(s.tcp_connections)], ["Disk busy (max)", pct(s.disk_busy_pct)],
                ["Disk reads / s", num(s.iops.read)], ["Disk writes / s", num(s.iops.write)],
                [s.queue_label, num(s.queue, 2)], ["Network errors (1 h)", num(s.network_errors_1h)],
                ["Link speed", bits(s.link_speed_bytes)], ["Last boot", bootAt ? fmtStamp(bootAt, tz).replace(/:\d\d (?=[A-Z])/, " ") : "—"],
              ] as const).map(([k, v]) => (
                <div key={k} className="flex flex-col"><dt className="text-pm-muted">{k}</dt><dd className="font-semibold tabular-nums text-pm-text">{v}</dd></div>
              ))}
            </dl>
          </div>
        </div>
        </>}
      </div>
    </section>
  );
});

function Panel({ title, now, children }: { title: string; now: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-pm-border p-4">
      <div className="mb-2 flex items-baseline justify-between gap-2"><span className="text-[13.5px] font-bold text-pm-text">{title}</span><span className="text-[12.5px] font-semibold tabular-nums text-pm-text">{now}</span></div>
      {children}
    </div>
  );
}

function Ring({ icon, label, value, lines, warn = 75 }: { icon: React.ReactNode; label: string; value: number | null; lines: string[]; warn?: number }) {
  const l = lvl(value, warn, 90);
  const R = 30, C = 2 * Math.PI * R, v = Math.min(100, Math.max(0, value ?? 0));
  return (
    <div className="flex items-center gap-3 rounded-xl bg-pm-surface2/60 p-3 sm:p-4" data-testid={`ring-${label}`}>
      <div className={`relative h-[76px] w-[76px] shrink-0 ${TXT[l]}`}>
        <svg viewBox="0 0 76 76" className="h-full w-full -rotate-90 overflow-visible">
          <defs>
            <linearGradient id={`rg-${label.replace(/\W/g, "")}`} x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stopColor="currentColor" stopOpacity="1" /><stop offset="100%" stopColor="currentColor" stopOpacity=".55" /></linearGradient>
            <filter id={`rf-${label.replace(/\W/g, "")}`} x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="2.5" /></filter>
          </defs>
          <circle cx="38" cy="38" r={R} fill="none" strokeWidth="7" className="stroke-pm-border" strokeOpacity=".7" />
          {value != null && <>
            <circle cx="38" cy="38" r={R} fill="none" strokeWidth="7" stroke="currentColor" strokeOpacity=".35" strokeLinecap="round" strokeDasharray={`${(v / 100) * C} ${C}`} filter={`url(#rf-${label.replace(/\W/g, "")})`} />
            <circle cx="38" cy="38" r={R} fill="none" strokeWidth="7" stroke={`url(#rg-${label.replace(/\W/g, "")})`} strokeLinecap="round" strokeDasharray={`${(v / 100) * C} ${C}`} />
          </>}
        </svg>
        <div className="absolute inset-0 flex items-center justify-center font-display text-[17px] font-[680] tabular-nums">{value == null ? "—" : `${Math.round(value)}%`}</div>
      </div>
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 text-[13px] font-bold text-pm-text [&>svg]:h-4 [&>svg]:w-4 [&>svg]:text-pm-muted">{icon}{label}</div>
        {lines.filter(Boolean).map((t) => <div key={t} className="text-[11.5px] leading-snug tabular-nums text-pm-muted">{t}</div>)}
      </div>
    </div>
  );
}

/** Server name with an edit (pencil) button for admins; the EC2 host name stays visible underneath. */
function ServerName({ s, canEdit, onRenamed }: { s: ServerData; canEdit: boolean; onRenamed: () => void }) {
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState(s.name);
  const ref = useRef<HTMLInputElement>(null);
  const { busy, run } = useAction();
  useEffect(() => { if (editing) { setVal(s.host_name && s.name === s.host_name ? "" : s.name); setTimeout(() => ref.current?.focus(), 0); } }, [editing, s.name, s.host_name]);
  async function save() {
    const ok = await run(() => api.put(`/servers/${s.id}/name`, { name: val }), val.trim() ? "Server renamed" : "Name reset to the host name");
    if (ok !== undefined) { setEditing(false); onRenamed(); }
  }
  if (editing) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <input ref={ref} value={val} maxLength={64} onChange={(e) => setVal(e.target.value)} placeholder={s.host_name || "Display name"} aria-label="Server display name" data-testid="rename-input"
          onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") setEditing(false); }}
          className="h-9 w-56 rounded-xl border border-pm-accent bg-pm-surface px-3 text-[15px] font-semibold text-pm-text focus:outline-none" />
        <button onClick={() => void save()} disabled={busy} className="flex h-9 items-center gap-1 rounded-xl bg-pm-accent px-3 text-[13px] font-semibold text-white" data-testid="rename-save"><Check className="h-4 w-4" />Save</button>
        <button onClick={() => setEditing(false)} className="flex h-9 w-9 items-center justify-center rounded-xl bg-pm-surface2 text-pm-muted hover:text-pm-text" aria-label="Cancel"><X className="h-4 w-4" /></button>
        <span className="w-full text-[11.5px] text-pm-muted">Leave empty to show the host name ({s.host_name || "—"}).</span>
      </div>
    );
  }
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5">
        <span className="truncate text-[19px] font-bold text-pm-text" data-testid="server-name">{s.name}</span>
        {canEdit && (
          <button onClick={() => setEditing(true)} title="Rename this server" aria-label={`Rename ${s.name}`} data-testid="rename-server"
            className="rounded-lg p-1.5 text-pm-muted transition hover:bg-pm-surface2 hover:text-pm-accent"><Pencil className="h-4 w-4" /></button>
        )}
      </div>
      {s.host_name && s.host_name !== s.name && <div className="font-mono text-[11.5px] text-pm-muted" data-testid="server-host">{s.host_name}</div>}
    </div>
  );
}

interface Pat { avg: number | null; peak: { value: number; at: string } | null; hours: (number | null)[]; busiest: number[]; quietest: number | null;
  spike_line?: number; spikes: { start: string; end: string; peak: number; at: string }[] }
const hourLabel = (h: number) => `${((h + 11) % 12) + 1} ${h < 12 ? "AM" : "PM"}`;

/** Busiest hours of the day (average per hour) and spikes far above that server's normal, from Prometheus history. */
function Patterns({ id, tz }: { id: string; tz: string }) {
  const [days, setDays] = useState(7);
  const [metric, setMetric] = useState<"cpu" | "memory">("cpu");
  const { data, error } = useFetch<{ cpu: Pat; memory: Pat }>(`/server-health/servers/${id}/patterns`, { days }, 300_000);
  const p = data?.[metric];
  const max = Math.max(1, ...(p?.hours ?? []).map((v) => v ?? 0));
  return (
    <div className="mt-5 rounded-xl border border-pm-border p-4" data-testid="patterns">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[13.5px] font-bold text-pm-text">Busiest hours and spikes</div>
          <div className="text-[12px] text-pm-muted">Average {metric === "cpu" ? "CPU" : "memory"} for each hour of the day over the last {days === 1 ? "24 hours" : `${days} days`}</div>
        </div>
        <div className="flex flex-wrap gap-2">
          <div className="flex rounded-lg bg-pm-surface2 p-0.5">{(["cpu", "memory"] as const).map((m) => (
            <button key={m} onClick={() => setMetric(m)} aria-pressed={metric === m} className={`rounded-md px-2.5 py-1 text-[12px] font-semibold ${metric === m ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted"}`}>{m === "cpu" ? "CPU" : "Memory"}</button>
          ))}</div>
          <div className="flex rounded-lg bg-pm-surface2 p-0.5">{[1, 7, 14].map((d) => (
            <button key={d} onClick={() => setDays(d)} aria-pressed={days === d} className={`rounded-md px-2.5 py-1 text-[12px] font-semibold ${days === d ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted"}`}>{d === 1 ? "24 h" : `${d} days`}</button>
          ))}</div>
        </div>
      </div>
      {error ? <p className="text-[13px] text-pm-bad">{error}</p> : !p ? <p className="flex items-center gap-2 text-[13px] text-pm-muted"><Loader2 className="h-4 w-4 animate-spin" />Reading history…</p> : (
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1.6fr,1fr]">
          <div>
            <div className="flex h-[120px] items-end gap-[3px]" role="img" aria-label="Average per hour of day">
              {p.hours.map((v, h) => {
                const top = p.busiest.includes(h);
                return (
                  <div key={h} className="group relative flex h-full flex-1 flex-col justify-end" title={`${hourLabel(h)}: ${v == null ? "no data" : `${v.toFixed(0)}% on average`}`}>
                    <div className={`w-full rounded-t-[4px] transition-all ${v == null ? "bg-pm-surface2" : top ? "bg-gradient-to-t from-amber-500/70 to-amber-400" : "bg-pm-accent"}`}
                      style={{ height: `${v == null ? 4 : Math.max(4, (v / max) * 100)}%`, opacity: v == null || top ? 1 : 0.35 + 0.5 * (v / max) }} />
                  </div>
                );
              })}
            </div>
            <div className="mt-1 flex justify-between text-[10.5px] text-pm-muted"><span>12 AM</span><span>6 AM</span><span>12 PM</span><span>6 PM</span><span>11 PM</span></div>
            <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-[12.5px] text-pm-muted">
              <span>Busiest: <b className="text-amber-700 dark:text-amber-400">{p.busiest.map(hourLabel).join(", ") || "—"}</b></span>
              <span>Quietest: <b className="text-pm-text">{p.quietest == null ? "—" : hourLabel(p.quietest)}</b></span>
              <span>Average: <b className="text-pm-text">{pct(p.avg)}</b></span>
              <span>Highest: <b className="text-pm-text">{p.peak ? `${pct(p.peak.value)} on ${fmtStamp(p.peak.at, tz)}` : "—"}</b></span>
            </div>
          </div>
          <div>
            <div className="mb-1.5 text-[12.5px] font-semibold text-pm-text">Spikes {p.spike_line != null && <span className="font-normal text-pm-muted">(far above normal for that hour)</span>}</div>
            {!p.spikes.length ? <p className="rounded-lg bg-pm-okbg px-3 py-2 text-[12.5px] font-semibold text-pm-ok">No unusual spikes in this period.</p> : (
              <ul className="space-y-1.5">{p.spikes.slice(0, 6).map((sp) => (
                <li key={sp.start} className="flex items-center justify-between gap-3 rounded-lg bg-pm-surface2 px-3 py-1.5 text-[12.5px]">
                  <span className="text-pm-text">{fmtStamp(sp.at, tz)}</span>
                  <span className="font-bold tabular-nums text-pm-bad">{pct(sp.peak)}</span>
                </li>
              ))}</ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
