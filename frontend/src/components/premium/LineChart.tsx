import { useEffect, useMemo, useRef, useState } from "react";

export interface Series { name: string; cls: string; points: [number, number | null][] }

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.max(200, Math.round(e[0].contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

const timeFmt = new Map<string, Intl.DateTimeFormat>();
function fmtTime(t: number, tz: string, withDay: boolean) {
  const k = tz + withDay;
  if (!timeFmt.has(k)) timeFmt.set(k, new Intl.DateTimeFormat("en-IN", { timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false, ...(withDay ? { day: "numeric", month: "short" } : {}) }));
  return timeFmt.get(k)!.format(new Date(t * 1000));
}
function niceMax(v: number) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v)!;
}

/** Time-series line chart (SVG): y grid, time axis in the display time zone, hover read-out. */
export function LineChart({ series, fmt, tipFmt, max, tz, height = 150, label }: {
  series: Series[]; fmt: (v: number) => string; tipFmt?: (v: number) => string; max?: number; tz: string; height?: number; label: string;
}) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const all = series.flatMap((s) => s.points);
  const t0 = Math.min(...all.map((p) => p[0])), t1 = Math.max(...all.map((p) => p[0]));
  const vmax = useMemo(() => max ?? niceMax(Math.max(0, ...all.map((p) => p[1] ?? 0)) * 1.1), [all, max]);
  // left margin fits the longest y label
  const PL = 12 + 6.4 * Math.max(...[0, 0.25, 0.5, 0.75, 1].map((f) => fmt(f * vmax).length)), PR = 8, PT = 8, PB = 22;
  const x = (t: number) => PL + ((t - t0) / Math.max(1, t1 - t0)) * (W - PL - PR);
  const y = (v: number) => PT + (1 - Math.min(1, Math.max(0, v / vmax))) * (height - PT - PB);
  const longSpan = t1 - t0 > 86400 * 1.5;
  if (!all.length) return <div className="flex items-center justify-center text-[12.5px] text-pm-muted" style={{ height }} ref={ref}>No data in this period</div>;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * vmax);
  const xt = Array.from({ length: 5 }, (_, i) => t0 + (i / 4) * (t1 - t0));
  const ref0 = series[0]?.points ?? [];
  const idx = hover === null ? null : ref0.reduce((best, p, i) => (Math.abs(x(p[0]) - hover) < Math.abs(x(ref0[best][0]) - hover) ? i : best), 0);
  /** Smooth line (monotone cubic) through the points; gaps (null) break the line. */
  const runs = (pts: [number, number | null][]) => {
    const out: [number, number][][] = []; let cur: [number, number][] = [];
    for (const [t, v] of pts) { if (v === null) { if (cur.length) out.push(cur); cur = []; } else cur.push([x(t), y(v)]); }
    if (cur.length) out.push(cur);
    return out;
  };
  const smooth = (p: [number, number][]) => {
    if (p.length < 3) return p.map(([a, b], i) => `${i ? "L" : "M"}${a.toFixed(1)},${b.toFixed(1)}`).join("");
    let d = `M${p[0][0].toFixed(1)},${p[0][1].toFixed(1)}`;
    for (let i = 0; i < p.length - 1; i++) {
      const p0 = p[Math.max(0, i - 1)], p1 = p[i], p2 = p[i + 1], p3 = p[Math.min(p.length - 1, i + 2)];
      const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      const lo = PT, hi = height - PB, cl = (v: number) => Math.min(hi, Math.max(lo, v));
      d += `C${c1x.toFixed(1)},${cl(c1y).toFixed(1)} ${c2x.toFixed(1)},${cl(c2y).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
    }
    return d;
  };
  const path = (pts: [number, number | null][]) => runs(pts).map(smooth).join("");
  const area = (pts: [number, number | null][]) => runs(pts).filter((p) => p.length > 1)
    .map((p) => `${smooth(p)}L${p[p.length - 1][0].toFixed(1)},${height - PB}L${p[0][0].toFixed(1)},${height - PB}Z`).join("");
  const uid = useMemo(() => Math.random().toString(36).slice(2, 8), []);
  return (
    <div ref={ref} className="relative select-none" role="img" aria-label={label}
      onMouseMove={(e) => setHover(e.clientX - e.currentTarget.getBoundingClientRect().left)} onMouseLeave={() => setHover(null)}>
      <svg width={W} height={height} className="block">
        {ticks.map((v) => (
          <g key={v}>
            <line x1={PL} x2={W - PR} y1={y(v)} y2={y(v)} className="stroke-pm-border" strokeOpacity={v ? 0.6 : 1} strokeDasharray={v ? "2 5" : undefined} />
            <text x={PL - 6} y={y(v) + 3.5} textAnchor="end" className="fill-pm-muted text-[10.5px] tabular-nums">{fmt(v)}</text>
          </g>
        ))}
        {xt.map((t, i) => (
          <text key={i} x={x(t)} y={height - 6} textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"} className="fill-pm-muted text-[10.5px]">{fmtTime(t, tz, longSpan)}</text>
        ))}
        {series.map((s, si) => {
          const last = [...s.points].reverse().find((p) => p[1] !== null);
          return (
            <g key={s.name} className={s.cls}>
              <defs>
                <linearGradient id={`lc-${uid}-${si}`} x1="0" x2="0" y1="0" y2="1">
                  <stop offset="0%" stopColor="currentColor" stopOpacity={series.length > 1 ? 0.16 : 0.28} />
                  <stop offset="100%" stopColor="currentColor" stopOpacity={0} />
                </linearGradient>
                <filter id={`lg-${uid}-${si}`} x="-5%" y="-30%" width="110%" height="160%"><feGaussianBlur stdDeviation="3" /></filter>
              </defs>
              <path d={area(s.points)} fill={`url(#lc-${uid}-${si})`} />
              <path d={path(s.points)} fill="none" stroke="currentColor" strokeWidth={3} strokeOpacity={0.35} filter={`url(#lg-${uid}-${si})`} />
              <path d={path(s.points)} fill="none" stroke="currentColor" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              {last && idxNull(hover) && <circle cx={x(last[0])} cy={y(last[1]!)} r={3.5} className="fill-current" stroke="var(--pm-surface)" strokeWidth={2} />}
            </g>
          );
        })}
        {idx !== null && ref0[idx] && (
          <g>
            <line x1={x(ref0[idx][0])} x2={x(ref0[idx][0])} y1={PT} y2={height - PB} className="stroke-pm-muted" strokeDasharray="2 3" />
            {series.map((s) => s.points[idx]?.[1] != null && (
              <circle key={s.name} cx={x(s.points[idx][0])} cy={y(s.points[idx][1]!)} r={3.5} className={`${s.cls} fill-current`} />
            ))}
          </g>
        )}
      </svg>
      {idx !== null && ref0[idx] && (
        <div className="pointer-events-none absolute top-1 z-10 rounded-lg border border-pm-border bg-pm-surface px-2.5 py-1.5 text-[11.5px] shadow-lg"
          style={{ left: Math.min(W - 150, Math.max(PL, x(ref0[idx][0]) + 10)) }}>
          <div className="mb-0.5 font-semibold text-pm-text">{fmtTime(ref0[idx][0], tz, true)}</div>
          {series.map((s) => (
            <div key={s.name} className="flex items-center gap-1.5 tabular-nums text-pm-text">
              <span className={`h-2 w-2 rounded-full bg-current ${s.cls}`} />{s.name}: <b>{s.points[idx]?.[1] == null ? "—" : (tipFmt ?? fmt)(s.points[idx][1]!)}</b>
            </div>
          ))}
        </div>
      )}
      {series.length > 1 && (
        <div className="mt-1 flex gap-4 text-[11.5px] text-pm-muted" style={{ paddingLeft: PL }}>
          {series.map((s) => <span key={s.name} className="flex items-center gap-1.5"><span className={`h-2 w-3 rounded-sm bg-current ${s.cls}`} />{s.name}</span>)}
        </div>
      )}
    </div>
  );
}

const idxNull = (h: number | null) => h === null;
