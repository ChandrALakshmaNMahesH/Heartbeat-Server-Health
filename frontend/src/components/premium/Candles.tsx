/** A rising run of stock-market candles (deterministic, decorative). Used by the opening reveal and the sign-in page.
 *  Each candle grows from its open price; `step` staggers them left to right. */
export function makeCandles(n: number, seed = 7) {
  let x = seed, p = 60;
  const rnd = () => ((x = (x * 9301 + 49297) % 233280) / 233280);
  return Array.from({ length: n }, (_, i) => {
    const drift = 1.6 + (i / n) * 1.6;
    const o = p, c = Math.max(8, o + (rnd() - 0.36) * 9 + drift * (rnd() > 0.25 ? 1 : -1.6));
    const hi = Math.max(o, c) + rnd() * 5, lo = Math.min(o, c) - rnd() * 5;
    p = c;
    return { o, c, hi, lo, up: c >= o };
  });
}

export function Candles({ n = 26, width = 1200, height = 320, step = 0.045, delay = 0, className = "", seed = 7, glow = true, trace = false }: {
  n?: number; width?: number; height?: number; step?: number; delay?: number; className?: string; seed?: number; glow?: boolean; trace?: boolean }) {
  const cs = makeCandles(n, seed);
  const max = Math.max(...cs.map((c) => c.hi)), min = Math.min(...cs.map((c) => c.lo));
  const y = (v: number) => height - 16 - ((v - min) / (max - min || 1)) * (height - 32);
  const w = width / n, bw = Math.max(4, w * 0.52);
  const trend = cs.map((c, i) => `${i ? "L" : "M"}${(i + 0.5) * w} ${y((c.o + c.c) / 2)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className={className} aria-hidden>
      {glow && <defs><filter id={`cg${seed}`} x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="4" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter></defs>}
      {trace ? <>
        <defs><linearGradient id={`tr${seed}`} x1="0" x2="1"><stop offset="0" stopColor="#3ccf8e" stopOpacity="0" /><stop offset=".25" stopColor="#3ccf8e" /><stop offset=".7" stopColor="#c9ffe6" /><stop offset="1" stopColor="#7fb4ff" /></linearGradient>
          <filter id={`tg${seed}`} x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="7" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter></defs>
        <path d={trend} pathLength={1000} fill="none" stroke={`url(#tr${seed})`} strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" filter={`url(#tg${seed})`}
          className="ma-trace" style={{ animationDelay: `${delay + n * step * 0.35}s` }} />
      </> : <path d={trend} fill="none" stroke="#7fb4ff" strokeOpacity=".35" strokeWidth="2" strokeDasharray="4 6" className="ma-candle-trend" style={{ animationDelay: `${delay + n * step}s` }} />}
      {trace && <g opacity=".35">{cs.map((c, i) => {
        const h = 10 + Math.abs(c.c - c.o) * 4 + (i % 5) * 3; const cx = (i + 0.5) * w;
        return <rect key={i} className="ma-candle" style={{ animationDelay: `${delay + i * step}s`, transformOrigin: `${cx}px ${height}px` }}
          x={cx - bw / 2} y={height - h} width={bw} height={h} rx="1.5" fill={c.up ? "#3ccf8e" : "#ff6b78"} />;
      })}</g>}
      <g filter={glow ? `url(#cg${seed})` : undefined}>
        {cs.map((c, i) => {
          const cx = (i + 0.5) * w, top = y(Math.max(c.o, c.c)), bot = y(Math.min(c.o, c.c));
          const col = c.up ? "#3ccf8e" : "#ff6b78";
          return (
            <g key={i} className="ma-candle" style={{ animationDelay: `${delay + i * step}s`, transformOrigin: `${cx}px ${y(c.o)}px` }}>
              <line x1={cx} x2={cx} y1={y(c.hi)} y2={y(c.lo)} stroke={col} strokeWidth="2" strokeLinecap="round" />
              <rect x={cx - bw / 2} y={top} width={bw} height={Math.max(3, bot - top)} rx="2" fill={col} fillOpacity={c.up ? 0.95 : 0.9} />
            </g>
          );
        })}
      </g>
    </svg>
  );
}
