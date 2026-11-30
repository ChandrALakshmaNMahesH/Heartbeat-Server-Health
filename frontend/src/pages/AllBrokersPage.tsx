import { memo, useMemo, useState } from "react";
import { CountUp, useFlash } from "@/components/premium/motion";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowRight, Boxes, Building2, CheckCircle2, Clock, HelpCircle, Radar } from "lucide-react";
import { StatTile } from "@/components/premium/StatTile";
import { FilterBar, type StatusFilter } from "@/components/premium/FilterBar";
import { AppGrid } from "@/components/premium/AppGrid";
import { ViewToggle, loadView, type ViewMode } from "@/components/premium/ViewToggle";
import { AppTile } from "@/components/premium/Heartbeat";
import { SearchBox, sortApps } from "@/pages/BrokerDashboardPage";
import { OverviewTabs } from "@/components/premium/OverviewTabs";
import { useLive } from "@/layouts/PremiumLayout";
import { Elapsed, fmtStamp } from "@/live/time";
import type { LiveBroker } from "@/live/types";

function brokerState(b: LiveBroker): { label: string; tone: "ok" | "bad" | "unk" } {
  if (!b.total) return { label: "No applications yet", tone: "unk" };
  if (b.down) return { label: `${b.down} down`, tone: "bad" };
  if (b.up && b.up === b.total - b.disabled) return { label: "All up", tone: "ok" };
  if (b.up) return { label: "Up · some unknown", tone: "ok" };
  return { label: "Awaiting heartbeats", tone: "unk" };
}

const BrokerCard = memo(function BrokerCard({ b, tz, timeout, index }: { b: LiveBroker; tz: string; timeout: number; index: number }) {
  const st = brokerState(b);
  const pct = b.total ? Math.round((b.up / b.total) * 100) : 0;
  const flash = useFlash(b.down);
  return (
    <Link to={`/broker/${encodeURIComponent(b.code)}`} className={`bk-card bk-${st.tone} group ${flash ? (b.down ? "ma-flash-bad" : "ma-flash-ok") : ""}`} style={{ animationDelay: `${index * 70}ms` }} data-testid={`broker-card-${b.code}`}>
      <span className="bk-stripe" />
      <div className="mb-5 flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="bk-avatar">{b.name.slice(0, 2).toUpperCase()}</div>
          <div className="min-w-0">
            <div className="truncate text-[18px] font-bold text-pm-text">{b.name}</div>
            <div className="font-mono text-[11.5px] text-pm-muted">{b.code}</div>
          </div>
        </div>
        <span className={`bk-badge bk-badge-${st.tone}`}><i className="bk-live" />{st.label}</span>
      </div>
      <div className={`grid gap-2 text-center ${b.unknown ? "grid-cols-4" : "grid-cols-3"}`}>
        {([["Total", b.total, "text-pm-text"], ["Up", b.up, "text-pm-ok"], ["Down", b.down, b.down ? "text-pm-bad" : "text-pm-text"], ...(b.unknown ? [["Unknown", b.unknown, "text-pm-unk"]] : [])] as const).map(([l, val, c]) => (
          <div key={l} className="bk-stat">
            <div className={`text-[22px] font-extrabold tabular-nums ${c}`}><CountUp to={Number(val)} /></div>
            <div className="text-[11px] font-medium text-pm-muted">{l}</div>
          </div>
        ))}
      </div>
      <div className="bk-bar" title={`${pct}% up`}><i style={{ width: `${pct}%` }} /></div>
      <div className="mt-4 flex items-center justify-between gap-2 text-[12.5px]">
        <span className="flex min-w-0 items-center gap-1.5 text-pm-muted" title={fmtStamp(b.last_activity_at, tz)}>
          <Clock className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">Last heartbeat: <Elapsed since={b.last_activity_at} warnAfter={timeout} /></span>
        </span>
        <span className="flex shrink-0 items-center gap-1 font-semibold text-pm-accent">Open <ArrowRight className="h-4 w-4 transition group-hover:translate-x-1" /></span>
      </div>
    </Link>
  );
});

const matches = (b: LiveBroker, s: StatusFilter) =>
  s === "ALL" || (s === "UP" && b.up > 0) || (s === "DOWN" && b.down > 0) || (s === "UNKNOWN" && b.unknown > 0);

export default function AllBrokersPage() {
  const { ready, apps, brokers, pendingUnresolved, defaults, tz } = useLive();
  const [query, setQuery] = useState("");
  const [params, setParams] = useSearchParams();
  const showApps = params.get("show") === "apps";
  const status = (["UP", "DOWN", "UNKNOWN"].includes(params.get("status") || "") ? params.get("status") : "ALL") as StatusFilter;
  const setStatus = (s: StatusFilter) => setParams((p) => { const n = new URLSearchParams(p); if (s === "ALL") n.delete("status"); else n.set("status", s); return n; }, { replace: true });
  /** Top boxes: Total Brokers -> broker cards; Total Applications / UP / DOWN -> every application, filtered. */
  const openApps = (s: StatusFilter) => { setQuery(""); setParams(s === "ALL" ? { show: "apps" } : { show: "apps", status: s }); };
  const openBrokers = () => { setQuery(""); setParams({}); };
  const [view, setView] = useState<ViewMode>(loadView);
  const totals = useMemo(() => ({
    up: apps.filter((a) => a.status === "UP").length,
    down: apps.filter((a) => a.status === "DOWN").length,
    unknown: apps.filter((a) => a.status === "UNKNOWN").length,
  }), [apps]);
  const counts = useMemo(() => ({
    ALL: brokers.length, UP: brokers.filter((b) => b.up).length, DOWN: brokers.filter((b) => b.down).length,
    UNKNOWN: brokers.filter((b) => b.unknown).length,
  }), [brokers]);
  const q = query.trim().toLowerCase();
  const shown = useMemo(() => brokers.filter((b) => matches(b, status) && (!q || b.name.toLowerCase().includes(q)
    || b.code.toLowerCase().includes(q) || apps.some((a) => a.broker_id === b.id && a.name.toLowerCase().includes(q)))), [brokers, apps, q, status]);

  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[26px] font-extrabold tracking-tight text-pm-text">Overview <span className="font-medium text-pm-accent">/ Heartbeat</span></h1>
          <p className="mt-1 text-[14px] text-pm-muted">
            Brokers and applications are discovered automatically from Elasticsearch.
            {defaults && <> A heartbeat is expected every {defaults.expected_interval_seconds} s; an application is DOWN after {defaults.timeout_seconds} s without one.</>}
          </p>
        </div>
        <OverviewTabs />
      </div>
      <div className={`mb-8 grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 ${totals.unknown ? "xl:grid-cols-5" : "xl:grid-cols-4"}`}>
        <StatTile icon={<Building2 className="h-7 w-7" />} value={ready ? <CountUp to={brokers.length} /> : "—"} label="Total Brokers" onClick={openBrokers} active={!showApps && status === "ALL" && !!brokers.length} hint="Show broker cards" />
        <StatTile icon={<Boxes className="h-7 w-7" />} value={ready ? <CountUp to={apps.length} /> : "—"} label="Total Applications" onClick={() => openApps("ALL")} active={showApps && status === "ALL"} hint="Show every application of every broker" />
        <StatTile icon={<CheckCircle2 className="h-7 w-7" />} value={ready ? <CountUp to={totals.up} /> : "—"} label="UP" tone="ok" onClick={() => openApps("UP")} active={showApps && status === "UP"} hint="Show all UP applications" />
        <StatTile icon={<AlertTriangle className="h-7 w-7" />} value={ready ? <CountUp to={totals.down} /> : "—"} label="DOWN" tone={totals.down ? "bad" : "unk"} onClick={() => openApps("DOWN")} active={showApps && status === "DOWN"} hint="Show all DOWN applications" />
        {!!totals.unknown && <StatTile icon={<HelpCircle className="h-7 w-7" />} value={totals.unknown} label="UNKNOWN" tone="unk" onClick={() => openApps("UNKNOWN")} active={showApps && status === "UNKNOWN"} />}
      </div>

      {!ready ? <SkeletonCards /> : !brokers.length ? (
        <div className="pm-card flex flex-col items-center px-6 py-16 text-center">
          <Radar className="mb-3 h-10 w-10 text-pm-accent" />
          <div className="text-[17px] font-bold text-pm-text">Waiting for brokers</div>
          <p className="mt-1 max-w-md text-[13.5px] text-pm-muted">As soon as a broker's logs arrive in Elasticsearch, it is registered here with its applications and gets its own dashboard.</p>
          {!!pendingUnresolved && <Link to="/unresolved" className="mt-4 text-[13.5px] font-semibold text-pm-accent">{pendingUnresolved} unresolved log source(s) need a broker →</Link>}
        </div>
      ) : showApps ? (
        <AllApps status={status} setStatus={setStatus} query={query} setQuery={setQuery} view={view} setView={setView} onBack={openBrokers} />
      ) : (
        <>
          <div className="mb-5"><FilterBar query={query} onQuery={setQuery} status={status} onStatus={setStatus} counts={counts} placeholder="Search brokers or applications" /></div>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2 min-[1100px]:grid-cols-3">
            {shown.map((b, i) => <BrokerCard key={b.id} b={b} tz={tz} timeout={defaults?.timeout_seconds ?? 30} index={i} />)}
          </div>
          {!shown.length && <div className="pm-card py-12 text-center text-pm-muted">No broker matches these filters. <button className="font-semibold text-pm-accent" onClick={() => { setQuery(""); setStatus("ALL"); }}>Clear filters</button></div>}
        </>
      )}
    </div>
  );
}

function SkeletonCards() {
  return (
    <div className="grid grid-cols-1 gap-5 md:grid-cols-2 2xl:grid-cols-3" aria-busy="true" aria-label="Loading">
      {[0, 1, 2].map((i) => <div key={i} className="pm-card h-[230px] animate-pulse bg-pm-surface2" />)}
    </div>
  );
}

function AllApps({ status, setStatus, query, setQuery, view, setView, onBack }: {
  status: StatusFilter; setStatus: (s: StatusFilter) => void; query: string; setQuery: (q: string) => void;
  view: ViewMode; setView: (v: ViewMode) => void; onBack: () => void;
}) {
  const { apps, brokers, tz } = useLive();
  const byId = useMemo(() => new Map(brokers.map((b) => [b.id, b])), [brokers]);
  const q = query.trim().toLowerCase();
  const shown = useMemo(() => apps.filter((a) => (status === "ALL" || a.status === status) && (!q || a.name.toLowerCase().includes(q)
    || (byId.get(a.broker_id)?.name || "").toLowerCase().includes(q))), [apps, status, q, byId]);
  const title = status === "ALL" ? "All applications" : `${status} applications`;
  return (
    <section data-testid="all-apps">
      <div className="mb-5 flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[18px] font-bold text-pm-text sm:text-[20px]">{title} <span className="text-pm-muted">· {shown.length}</span></h2>
            <p className="text-[13px] text-pm-muted">Across every broker you can see. Click an application for its history.</p>
          </div>
          <button onClick={onBack} className="text-[13px] font-semibold text-pm-accent hover:underline">← Back to brokers</button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SearchBox value={query} onChange={setQuery} placeholder="Search applications or brokers" />
          <ViewToggle view={view} onView={setView} />
        </div>
      </div>
      {!shown.length ? (
        <div className="py-10 text-center text-pm-muted">No applications match these filters. <button className="font-semibold text-pm-accent" onClick={() => { setQuery(""); setStatus("ALL"); }}>Clear filters</button></div>
      ) : view === "list" ? (
        <div className="pm-card overflow-hidden"><AppGrid apps={shown} brokers={brokers} tz={tz} showBroker /></div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 min-[1360px]:grid-cols-4">
          {sortApps(shown).map((a) => {
            const b = byId.get(a.broker_id);
            return <AppTile key={a.id} app={a} tz={tz} code={b?.code || ""} broker={b?.name} />;
          })}
        </div>
      )}
    </section>
  );
}
