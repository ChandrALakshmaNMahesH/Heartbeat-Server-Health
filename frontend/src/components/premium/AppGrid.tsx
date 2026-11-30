import { memo, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowDown, ArrowUp, ChevronRight } from "lucide-react";
import { Elapsed, fmtStamp } from "@/live/time";
import type { LiveApp, LiveBroker } from "@/live/types";
import { BeatMeter } from "@/components/premium/Heartbeat";
import { useFlash } from "@/components/premium/motion";

type Col = "status" | "name" | "broker" | "last" | "expected" | "monitoring";
const RANK: Record<string, number> = { DOWN: 0, UNKNOWN: 1, UP: 2, DISABLED: 3 };
const PILL: Record<string, [string, string, string]> = {
  UP: ["Running", "bg-pm-okbg text-pm-ok", "bg-pm-ok"],
  DOWN: ["Stopped", "bg-pm-bad text-white", "bg-pm-bad"],
  UNKNOWN: ["Waiting", "bg-pm-unkbg text-pm-unk", "bg-pm-unk"],
  DISABLED: ["Not monitored", "bg-pm-unkbg text-pm-unk", "bg-pm-unk"],
};

/** Data-grid list of applications: sortable columns, live values, click a row for its history. */
export function AppGrid({ apps, brokers, tz, showBroker }: { apps: LiveApp[]; brokers: LiveBroker[]; tz: string; showBroker?: boolean }) {
  const [sort, setSort] = useState<{ col: Col; asc: boolean }>({ col: "status", asc: true });
  const byId = useMemo(() => new Map(brokers.map((b) => [b.id, b])), [brokers]);
  const rows = useMemo(() => {
    const key = (a: LiveApp): string | number => {
      switch (sort.col) {
        case "status": return RANK[a.status] ?? 9;
        case "name": return a.name.toLowerCase();
        case "broker": return (byId.get(a.broker_id)?.name || "").toLowerCase();
        case "last": return a.last_heartbeat_at ? Date.parse(a.last_heartbeat_at) : 0;
        case "expected": return a.expected_interval_seconds;
        case "monitoring": return a.monitoring;
      }
    };
    return [...apps].sort((x, y) => {
      const a = key(x), b = key(y);
      const c = a < b ? -1 : a > b ? 1 : x.name.localeCompare(y.name);
      return sort.asc ? c : -c;
    });
  }, [apps, sort, byId]);
  const head = (col: Col, label: string, cls = "") => (
    <th scope="col" className={`sticky top-0 z-10 bg-pm-surface2 px-3 py-2.5 text-left text-[12px] font-bold text-pm-muted ${cls}`}
      aria-sort={sort.col === col ? (sort.asc ? "ascending" : "descending") : "none"}>
      <button type="button" className="inline-flex items-center gap-1 hover:text-pm-text" onClick={() => setSort((s) => ({ col, asc: s.col === col ? !s.asc : true }))}>
        {label}{sort.col === col && (sort.asc ? <ArrowUp className="h-3.5 w-3.5" /> : <ArrowDown className="h-3.5 w-3.5" />)}
      </button>
    </th>
  );
  return (
    <div className="overflow-x-auto" data-testid="app-grid">
      <table className="w-full min-w-[760px] border-collapse text-[13px]">
        <thead>
          <tr>
            {head("status", "Status", "w-[130px]")}
            {head("name", "Application")}
            {showBroker && head("broker", "Broker")}
            {head("last", "Last heartbeat")}
            <th scope="col" className="sticky top-0 z-10 w-[220px] bg-pm-surface2 px-3 py-2.5 text-left text-[12px] font-bold text-pm-muted">Since last beat</th>
            {head("expected", "Expected", "text-right")}
            {head("monitoring", "Monitoring")}
            <th className="sticky top-0 z-10 w-8 bg-pm-surface2" aria-label="Open" />
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => <Row key={a.id} app={a} broker={byId.get(a.broker_id)} tz={tz} showBroker={showBroker} />)}
        </tbody>
      </table>
    </div>
  );
}

const Row = memo(function Row({ app, broker, tz, showBroker }: { app: LiveApp; broker?: LiveBroker; tz: string; showBroker?: boolean }) {
  const nav = useNavigate();
  const [label, pill, bar] = PILL[app.status] ?? PILL.UNKNOWN;
  const href = `/broker/${encodeURIComponent(broker?.code || "")}/app/${app.id}`;
  const monOk = app.monitoring === "Active";
  const flash = useFlash(app.status);
  return (
    <tr data-testid={`app-row-${app.name}`} data-status={app.status} tabIndex={0} title="Open history"
      onClick={() => nav(href)} onKeyDown={(e) => { if (e.key === "Enter") nav(href); }}
      className={`cursor-pointer border-t border-pm-border transition hover:bg-pm-surface2 focus:bg-pm-surface2 focus:outline-none ${flash ? (app.status === "DOWN" ? "ma-row-bad" : "ma-row-ok") : ""}`}>
      <td className="relative px-3 py-2.5">
        <span className={`absolute inset-y-0 left-0 w-1 ${bar}`} />
        <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1 text-[12px] font-extrabold ${pill}`}>
          {app.status !== "DOWN" && <span className={`h-1.5 w-1.5 rounded-full ${bar}`} />}{label}
        </span>
      </td>
      <td className="px-3 py-2.5 font-semibold text-pm-text">{app.name}</td>
      {showBroker && <td className="whitespace-nowrap px-3 py-2.5 text-pm-text">{broker?.name}</td>}
      <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-pm-text">{app.last_heartbeat_at ? fmtStamp(app.last_heartbeat_at, tz) : <span className="text-pm-muted">never received</span>}</td>
      <td className="px-3 py-2.5 tabular-nums text-pm-text">
        <div className="flex items-center gap-3"><span className="w-24 shrink-0 whitespace-nowrap"><Elapsed since={app.last_heartbeat_at} warnAfter={app.timeout_seconds} /></span>
          <span className="min-w-[70px] flex-1"><BeatMeter app={app} compact /></span></div></td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums text-pm-text">{app.expected_interval_seconds} s</td>
      <td className="whitespace-nowrap px-3 py-2.5 text-pm-text">
        <span className={`mr-1.5 inline-block h-2 w-2 rounded-full align-middle ${monOk ? "bg-pm-ok" : app.status === "DISABLED" ? "bg-pm-unk" : "bg-amber-500"}`} />{app.monitoring}
      </td>
      <td className="px-2 text-pm-muted"><ChevronRight className="h-4 w-4" /></td>
    </tr>
  );
});
