import { useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Search, X } from "lucide-react";
import { type StatusFilter } from "@/components/premium/FilterBar";
import { AppTile, HeartbeatBand } from "@/components/premium/Heartbeat";
import { AppGrid } from "@/components/premium/AppGrid";
import { BrokerTabs } from "@/components/premium/BrokerTabs";
import { ViewToggle, loadView, type ViewMode } from "@/components/premium/ViewToggle";
import { useLive } from "@/layouts/PremiumLayout";
import type { LiveApp } from "@/live/types";

export default function BrokerDashboardPage() {
  const { code = "" } = useParams();
  const { ready, apps, brokers, tz, defaults } = useLive();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<StatusFilter>("ALL");
  const [view, setView] = useState<ViewMode>(loadView);
  const listRef = useRef<HTMLElement>(null);
  const b = brokers.find((x) => x.code === decodeURIComponent(code));
  const mine = useMemo(() => (b ? apps.filter((a) => a.broker_id === b.id) : []), [apps, b]);
  const q = query.trim().toLowerCase();
  const shown = useMemo(() => mine.filter((a) => (status === "ALL" || a.status === status) && (!q || a.name.toLowerCase().includes(q)
    || (a.host || "").toLowerCase().includes(q))), [mine, status, q]);

  if (!b) {
    return !ready ? <div className="py-20 text-center text-pm-muted" aria-busy="true">Loading…</div> : (
      <div className="pm-card mx-auto max-w-lg p-10 text-center">
        <div className="text-[17px] font-bold text-pm-text">Broker not found</div>
        <p className="mt-1 text-[13.5px] text-pm-muted">It may have been removed, or you do not have access to it.</p>
        <Link to="/" className="mt-4 inline-block font-semibold text-pm-accent">← Overview</Link>
      </div>
    );
  }
  const expected = defaults?.expected_interval_seconds ?? 30;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6">
        <div className="mb-1 text-[12.5px] text-pm-muted"><Link to="/" className="hover:text-pm-accent">Overview</Link> / <Link to={`/broker/${encodeURIComponent(b.code)}`} className="hover:text-pm-accent">{b.name}</Link> / Heartbeat</div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">{b.name} Monitoring <span className="font-medium text-pm-accent">/ Heartbeat Status</span></h1>
          <BrokerTabs broker={b} />
        </div>
      </div>
      <HeartbeatBand total={b.total} up={b.up} down={b.down} unknown={b.unknown} last={b.last_activity_at} status={status}
        onStatus={(x) => { setStatus(x); listRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }}
        every={expected} limit={defaults?.timeout_seconds ?? 30} />

      <section ref={listRef} className="scroll-mt-4">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <SearchBox value={query} onChange={setQuery} placeholder="Search applications or hosts" />
          <ViewToggle view={view} onView={setView} />
        </div>
        {!mine.length ? (
          <div className="py-12 text-center text-pm-muted">No applications have been discovered for this broker yet. They appear here automatically.</div>
        ) : view === "list" ? (
          !!shown.length && <div className="pm-card overflow-hidden"><AppGrid apps={shown} brokers={brokers} tz={tz} /></div>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 min-[1360px]:grid-cols-4">
            {sortApps(shown).map((a) => <AppTile key={a.id} app={a} tz={tz} code={b.code} />)}
          </div>
        )}
        {!!mine.length && !shown.length && (
          <div className="pm-card py-10 text-center text-pm-muted">No applications match these filters. <button className="font-semibold text-pm-accent" onClick={() => { setQuery(""); setStatus("ALL"); }}>Clear filters</button></div>
        )}
      </section>
    </div>
  );
}

/** Stopped first, then running, then the rest; by name inside each group. */
export function sortApps(xs: LiveApp[]) {
  const rank: Record<string, number> = { DOWN: 0, UP: 1, UNKNOWN: 2, DISABLED: 3 };
  return [...xs].sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9) || a.name.localeCompare(b.name));
}

export function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="relative block w-full sm:w-80">
      <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-pm-muted" />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className="h-11 w-full rounded-xl border border-pm-border bg-pm-surface pl-10 pr-9 text-[14px] text-pm-text shadow-sm outline-none placeholder:text-pm-muted focus:border-pm-accent" />
      {value && <button type="button" onClick={() => onChange("")} aria-label="Clear search" className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-pm-muted hover:text-pm-text"><X className="h-4 w-4" /></button>}
    </label>
  );
}
