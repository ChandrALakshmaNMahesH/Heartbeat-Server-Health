import { memo, useEffect, useState } from "react";

/** One shared 1-second clock; only components that show elapsed time subscribe to it. */
const listeners = new Set<(n: number) => void>();
let timer: ReturnType<typeof setInterval> | null = null;
function subscribe(fn: (n: number) => void) {
  listeners.add(fn);
  if (!timer) timer = setInterval(() => { const n = Date.now(); listeners.forEach((l) => l(n)); }, 1000);
  return () => { listeners.delete(fn); if (!listeners.size && timer) { clearInterval(timer); timer = null; } };
}
export function useNow(): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => subscribe(setNow), []);
  return now;
}

export function secondsSince(iso: string | null | undefined, now = Date.now()): number | null {
  if (!iso) return null;
  return Math.max(0, Math.floor((now - new Date(iso).getTime()) / 1000));
}

export function fmtElapsed(s: number | null): string {
  if (s === null) return "—";
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min ago`;
  const d = Math.floor(s / 86400);
  return `${d} day${d > 1 ? "s" : ""} ago`;
}

const fmtCache = new Map<string, Intl.DateTimeFormat>();
export function fmtStamp(iso: string | null | undefined, tz = "Asia/Kolkata"): string {
  if (!iso) return "—";
  let f = fmtCache.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-IN", { timeZone: tz, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    fmtCache.set(tz, f);
  }
  const short = tz === "Asia/Kolkata" ? "IST" : tz;
  return `${f.format(new Date(iso))} ${short}`;
}

/** Live "x s ago" text; re-renders itself only. */
export const Elapsed = memo(function Elapsed({ since, warnAfter, className = "" }: { since: string | null; warnAfter?: number; className?: string }) {
  const now = useNow();
  const s = secondsSince(since, now);
  const warn = warnAfter !== undefined && s !== null && s > warnAfter;
  return <span className={`${className} ${warn ? "font-semibold text-pm-bad" : ""}`} title={since ?? undefined}>{since ? fmtElapsed(s) : "never"}</span>;
});
