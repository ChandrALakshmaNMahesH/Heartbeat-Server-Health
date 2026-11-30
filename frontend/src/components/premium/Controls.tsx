import { useMemo, useState } from "react";
import { Clock, Minus, Plus, X } from "lucide-react";

/* Premium setting controls: nothing to type. Values stay in the same formats the API uses
   ("08:30-18:30", "08:30,17:30", whole numbers), so saving is unchanged. */

const pad = (n: number) => String(n).padStart(2, "0");
export const toMin = (t: string) => { const [h, m] = t.split(":").map(Number); return (h || 0) * 60 + (m || 0); };
export const fromMin = (m: number) => `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`;
export const ampm = (t: string) => { const m = toMin(t), h = Math.floor(m / 60); return `${((h + 11) % 12) + 1}:${pad(m % 60)} ${h < 12 ? "AM" : "PM"}`; };

/** Hour / minute / AM-PM picker for one time of day ("HH:MM", 24 h). */
export function TimeSelect({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  const m = toMin(value), h24 = Math.floor(m / 60), min = m % 60, pm = h24 >= 12, h12 = ((h24 + 11) % 12) + 1;
  const set = (h: number, mm: number, p: boolean) => onChange(fromMin(((h % 12) + (p ? 12 : 0)) * 60 + mm));
  const sel = "ctl-select";
  return (
    <div className="ctl-time" role="group" aria-label={label}>
      <Clock className="h-4 w-4 shrink-0 text-pm-accent" />
      <select className={sel} value={h12} onChange={(e) => set(Number(e.target.value), min, pm)} aria-label={`${label} hour`}>
        {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => <option key={h} value={h}>{h}</option>)}
      </select>
      <span className="text-pm-muted">:</span>
      <select className={sel} value={min - (min % 5)} onChange={(e) => set(h12, Number(e.target.value), pm)} aria-label={`${label} minutes`}>
        {Array.from({ length: 12 }, (_, i) => i * 5).map((x) => <option key={x} value={x}>{pad(x)}</option>)}
      </select>
      <span className="ctl-ampm">
        {(["AM", "PM"] as const).map((x) => (
          <button key={x} type="button" aria-pressed={(x === "PM") === pm} onClick={() => set(h12, min, x === "PM")}>{x}</button>
        ))}
      </span>
    </div>
  );
}

/** Day bar from midnight to midnight with the chosen window shaded and the market hours marked. */
function DayBar({ from, to, marks = [] }: { from: number; to: number; marks?: number[] }) {
  const pos = (m: number) => `${(m / 1440) * 100}%`;
  return (
    <div className="ctl-daybar" aria-hidden>
      <span className="ctl-daybar-mkt" style={{ left: pos(9 * 60 + 15), width: `${((15 * 60 + 30 - (9 * 60 + 15)) / 1440) * 100}%` }} title="Market 9:15 AM – 3:30 PM" />
      {to > from && <span className="ctl-daybar-win" style={{ left: pos(from), width: `${((to - from) / 1440) * 100}%` }} />}
      {marks.map((m) => <i key={m} className="ctl-daybar-mark" style={{ left: pos(m) }} />)}
      <span className="ctl-daybar-ticks">{["12 AM", "6 AM", "12 PM", "6 PM", "12 AM"].map((t, i) => <b key={i}>{t}</b>)}</span>
    </div>
  );
}

/** "08:30-18:30" as two time pickers and a day bar. */
export function TimeWindow({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [a, b] = (value || "08:30-18:30").split("-");
  const from = toMin(a || "08:30"), to = toMin(b || "18:30");
  const bad = to <= from;
  return (
    <div className="ctl-panel" data-testid="ctl-window">
      <div className="flex flex-wrap items-center gap-2">
        <TimeSelect label="From" value={a || "08:30"} onChange={(v) => onChange(`${v}-${b || "18:30"}`)} />
        <span className="px-1 text-[13px] font-semibold text-pm-muted">to</span>
        <TimeSelect label="To" value={b || "18:30"} onChange={(v) => onChange(`${a || "08:30"}-${v}`)} />
        <span className={`ml-auto rounded-lg px-2.5 py-1 text-[12px] font-bold ${bad ? "bg-pm-badbg text-pm-bad" : "bg-pm-okbg text-pm-ok"}`}>
          {bad ? "End must be after start" : `${Math.floor((to - from) / 60)} h ${(to - from) % 60 ? `${(to - from) % 60} min` : ""}`}</span>
      </div>
      <DayBar from={from} to={to} />
    </div>
  );
}

/** "08:30,17:30" as removable chips plus "Add time". */
export function TimeChips({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const list = useMemo(() => (value || "").split(",").map((x) => x.trim()).filter(Boolean).sort((x, y) => toMin(x) - toMin(y)), [value]);
  const [adding, setAdding] = useState<string | null>(null);
  const save = (xs: string[]) => onChange([...new Set(xs)].sort((x, y) => toMin(x) - toMin(y)).join(","));
  return (
    <div className="ctl-panel" data-testid="ctl-times">
      <div className="flex flex-wrap items-center gap-2">
        {list.map((t) => (
          <span key={t} className="ctl-chip">
            <Clock className="h-3.5 w-3.5" />{ampm(t)}
            <button type="button" onClick={() => save(list.filter((x) => x !== t))} aria-label={`Remove ${ampm(t)}`} disabled={list.length <= 1}><X className="h-3.5 w-3.5" /></button>
          </span>
        ))}
        {adding === null ? (
          <button type="button" className="ctl-add" onClick={() => setAdding("12:00")} data-testid="ctl-add-time"><Plus className="h-4 w-4" />Add time</button>
        ) : (
          <span className="flex flex-wrap items-center gap-2">
            <TimeSelect label="New report time" value={adding} onChange={setAdding} />
            <button type="button" className="ctl-add ctl-add-on" onClick={() => { save([...list, adding]); setAdding(null); }}>Add</button>
            <button type="button" className="text-[12.5px] font-semibold text-pm-muted hover:text-pm-text" onClick={() => setAdding(null)}>Cancel</button>
          </span>
        )}
      </div>
      <DayBar from={0} to={0} marks={list.map(toMin)} />
    </div>
  );
}

/** − value + with quick presets. */
export function Stepper({ value, onChange, min = 1, max = 9999, step = 1, unit, presets, label }: {
  value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; unit: string; presets?: number[]; label: string }) {
  const clamp = (v: number) => Math.min(max, Math.max(min, v));
  const v = Number.isFinite(value) ? value : min;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="ctl-stepper" role="group" aria-label={label}>
        <button type="button" onClick={() => onChange(clamp(v - step))} disabled={v <= min} aria-label={`Less ${label}`}><Minus className="h-4 w-4" /></button>
        <span className="min-w-[72px] text-center"><b className="tabular-nums">{v}</b> <span className="text-pm-muted">{unit}</span></span>
        <button type="button" onClick={() => onChange(clamp(v + step))} disabled={v >= max} aria-label={`More ${label}`}><Plus className="h-4 w-4" /></button>
      </div>
      {presets?.map((p) => (
        <button key={p} type="button" onClick={() => onChange(p)} aria-pressed={p === v} className={`ctl-preset ${p === v ? "ctl-preset-on" : ""}`}>{p}</button>
      ))}
    </div>
  );
}

/** Warning and critical thresholds on one 0–100 % track (two handles), with a live example. */
export function Thresholds({ warn, crit, onChange }: { warn: number; crit: number; onChange: (w: number, c: number) => void }) {
  const w = Number.isFinite(warn) ? warn : 75, c = Number.isFinite(crit) ? crit : 90;
  const style = { "--w": `${w}%`, "--c": `${c}%` } as React.CSSProperties;
  return (
    <div className="ctl-panel" data-testid="ctl-thresholds">
      <div className="ctl-thr" style={style}>
        <div className="ctl-thr-track" />
        <input type="range" min={10} max={99} value={w} aria-label="Warning above (%)" onChange={(e) => { const n = Number(e.target.value); onChange(Math.min(n, c - 1), c); }} className="ctl-thr-in ctl-thr-w" />
        <input type="range" min={11} max={100} value={c} aria-label="Critical above (%)" onChange={(e) => { const n = Number(e.target.value); onChange(w, Math.max(n, w + 1)); }} className="ctl-thr-in ctl-thr-c" />
        <span className="ctl-thr-tag ctl-thr-tag-w" style={{ left: "var(--w)" }}>Warning {w}%</span>
        <span className="ctl-thr-tag ctl-thr-tag-c" style={{ left: "var(--c)" }}>Critical {c}%</span>
      </div>
      <div className="mt-9 grid grid-cols-3 gap-2 text-center text-[12px]">
        <span className="rounded-lg bg-pm-okbg px-2 py-1.5 font-semibold text-pm-ok">Below {w}% · no email</span>
        <span className="rounded-lg bg-amber-500/10 px-2 py-1.5 font-semibold text-amber-700 dark:text-amber-400">{w}–{c - 1}% · Warning</span>
        <span className="rounded-lg bg-pm-badbg px-2 py-1.5 font-semibold text-pm-bad">{c}% and up · Critical</span>
      </div>
    </div>
  );
}

/** On/off switch with a label and a hint. */
export function Toggle({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <button type="button" onClick={() => onChange(!on)} aria-pressed={on} className="ctl-toggle">
      <span className={`ctl-switch ${on ? "ctl-switch-on" : ""}`}><i /></span>
      <span className="text-left"><span className="block text-[13.5px] font-semibold text-pm-text">{label}</span>{hint && <span className="block text-[12px] text-pm-muted">{hint}</span>}</span>
    </button>
  );
}

/** Today / 7 days / 30 days / Custom (from-to dates). Gives the query to send: {since, until?}. */
export type Period = { kind: "1" | "7" | "30" | "custom"; from: string; to: string };
export const defaultPeriod = (kind: Period["kind"] = "1"): Period => {
  const d = new Date(), iso = (x: Date) => `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;
  const w = new Date(d.getTime() - 6 * 86_400_000);
  return { kind, from: iso(w), to: iso(d) };
};
export function periodQuery(p: Period): { since: string; until?: string } {
  if (p.kind === "custom") {
    const from = new Date(`${p.from}T00:00:00`), to = new Date(`${p.to}T23:59:59`);
    return { since: from.toISOString(), until: to.toISOString() };
  }
  const start = new Date(); start.setHours(0, 0, 0, 0);
  if (p.kind !== "1") start.setDate(start.getDate() - (Number(p.kind) - 1));
  return { since: start.toISOString() };
}
export function PeriodPicker({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  const opts: [Period["kind"], string][] = [["1", "Today"], ["7", "7 days"], ["30", "30 days"], ["custom", "Custom"]];
  const [open, setOpen] = useState(false);
  const label = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  return (
    <div className="relative flex flex-wrap items-center gap-2">
      <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Period">
        {opts.map(([k, l]) => (
          <button key={k} type="button" aria-pressed={value.kind === k} data-testid={`period-${k}`} aria-expanded={k === "custom" ? open : undefined}
            onClick={() => { if (k === "custom") setOpen(true); else { setOpen(false); onChange({ ...value, kind: k }); } }}
            className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold transition ${value.kind === k ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted hover:text-pm-text"}`}>
            {k === "custom" && value.kind === "custom" ? `${label(value.from)} – ${label(value.to)}` : l}</button>
        ))}
      </div>
      {open && <RangeCalendar from={value.from} to={value.to} onClose={() => setOpen(false)}
        onApply={(from, to) => { onChange({ kind: "custom", from, to }); setOpen(false); }} />}
    </div>
  );
}

const isoD = (x: Date) => `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;

/** Pop-up month calendar: click the first day, then the last day, then Apply. */
function RangeCalendar({ from, to, onApply, onClose }: { from: string; to: string; onApply: (f: string, t: string) => void; onClose: () => void }) {
  const today = isoD(new Date());
  const [a, setA] = useState<string>(from);
  const [b, setB] = useState<string | null>(to);
  const [hover, setHover] = useState<string | null>(null);
  const [month, setMonth] = useState(() => { const d = new Date(`${to || today}T00:00:00`); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const days = useMemo(() => {
    const first = new Date(month), start = (first.getDay() + 6) % 7, n = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
    return [...Array(start).fill(null), ...Array.from({ length: n }, (_, i) => isoD(new Date(first.getFullYear(), first.getMonth(), i + 1)))];
  }, [month]);
  const end = b ?? hover;
  const lo = end && end < a ? end : a, hi = end && end < a ? a : end;
  const pick = (d: string) => { if (b !== null || d < a) { setA(d); setB(null); } else setB(d); };
  const quick: [string, number][] = [["Yesterday", 1], ["Last 7 days", 6], ["Last 30 days", 29], ["Last 90 days", 89]];
  return (
    <>
      <div className="fixed inset-0 z-40" onClick={onClose} aria-hidden />
      <div className="cal-pop" role="dialog" aria-label="Choose dates" data-testid="range-calendar">
        <div className="flex gap-4">
          <div className="hidden w-32 shrink-0 flex-col gap-1 border-r border-pm-border pr-3 sm:flex">
            {quick.map(([l, n]) => (
              <button key={l} type="button" className="rounded-lg px-2.5 py-1.5 text-left text-[12.5px] font-semibold text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"
                onClick={() => { const t = new Date(); const f = new Date(t.getTime() - n * 86_400_000); if (l === "Yesterday") { setA(isoD(f)); setB(isoD(f)); } else { setA(isoD(f)); setB(isoD(t)); } }}>{l}</button>
            ))}
          </div>
          <div className="w-[264px]">
            <div className="mb-2 flex items-center justify-between">
              <button type="button" className="cal-nav" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))} aria-label="Previous month">‹</button>
              <b className="text-[14px] text-pm-text">{month.toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</b>
              <button type="button" className="cal-nav" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))} aria-label="Next month"
                disabled={isoD(new Date(month.getFullYear(), month.getMonth() + 1, 1)) > today}>›</button>
            </div>
            <div className="grid grid-cols-7 text-center text-[11px] font-semibold text-pm-muted">{["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <span key={d} className="py-1">{d}</span>)}</div>
            <div className="grid grid-cols-7 gap-y-1" onMouseLeave={() => setHover(null)}>
              {days.map((d, i) => d === null ? <span key={i} /> : (
                <button key={d} type="button" disabled={d > today} onClick={() => pick(d)} onMouseEnter={() => setHover(d)}
                  className={`cal-day ${d === lo || d === hi ? "cal-edge" : lo && hi && d > lo && d < hi ? "cal-in" : ""} ${d === today ? "cal-today" : ""}`}>
                  {Number(d.slice(8))}</button>
              ))}
            </div>
          </div>
        </div>
        <div className="mt-3 flex items-center justify-between gap-2 border-t border-pm-border pt-3">
          <span className="text-[12.5px] text-pm-muted">{b ? `${lo} → ${hi}` : "Now click the last day"}</span>
          <span className="flex gap-2">
            <button type="button" className="rounded-lg px-3 py-1.5 text-[12.5px] font-semibold text-pm-muted hover:text-pm-text" onClick={onClose}>Cancel</button>
            <button type="button" className="rounded-lg bg-pm-accent px-3.5 py-1.5 text-[12.5px] font-bold text-white disabled:opacity-50" disabled={!b} onClick={() => b && onApply(lo!, hi!)} data-testid="range-apply">Apply</button>
          </span>
        </div>
      </div>
    </>
  );
}
