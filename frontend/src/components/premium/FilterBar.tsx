import { Search, X } from "lucide-react";

export type StatusFilter = "ALL" | "UP" | "DOWN" | "UNKNOWN";

const CHIPS: { id: StatusFilter; label: string; dot: string }[] = [
  { id: "ALL", label: "All", dot: "" },
  { id: "UP", label: "Up", dot: "bg-pm-ok" },
  { id: "DOWN", label: "Down", dot: "bg-pm-bad" },
  { id: "UNKNOWN", label: "Unknown", dot: "bg-pm-unk" },
];

/** Search box + UP/DOWN/UNKNOWN chips + Clear filters. Counts are shown on the chips. */
export function FilterBar({ query, onQuery, status, onStatus, counts, placeholder }: {
  query: string; onQuery: (v: string) => void; status: StatusFilter; onStatus: (s: StatusFilter) => void;
  counts: Record<StatusFilter, number>; placeholder: string;
}) {
  const chips = CHIPS.filter((c) => c.id !== "UNKNOWN" || counts.UNKNOWN > 0 || status === "UNKNOWN");
  const active = !!query || status !== "ALL";
  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <div className="relative w-full sm:w-72">
        <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-pm-muted" />
        <input value={query} onChange={(e) => onQuery(e.target.value)} placeholder={placeholder} aria-label={placeholder}
          className="h-9 w-full rounded-xl border border-pm-border bg-pm-surface pl-9 pr-8 text-[13.5px] text-pm-text placeholder:text-pm-muted focus:border-pm-accent focus:outline-none" />
        {query && <button onClick={() => onQuery("")} className="absolute right-2 top-2 rounded p-0.5 text-pm-muted hover:text-pm-text" aria-label="Clear search"><X className="h-4 w-4" /></button>}
      </div>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Status filter">
        {chips.map((c) => (
          <button key={c.id} onClick={() => onStatus(c.id)} aria-pressed={status === c.id}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-semibold transition ${status === c.id ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`}>
            {c.dot && <span className={`h-2 w-2 rounded-full ${c.dot}`} />}{c.label}
            <span className={`tabular-nums ${status === c.id ? "text-white/80" : "text-pm-muted"}`}>{counts[c.id]}</span>
          </button>
        ))}
      </div>
      {active && (
        <button onClick={() => { onQuery(""); onStatus("ALL"); }} className="flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[12.5px] font-semibold text-pm-accent hover:bg-pm-accentbg">
          <X className="h-3.5 w-3.5" />Clear filters
        </button>
      )}
    </div>
  );
}
