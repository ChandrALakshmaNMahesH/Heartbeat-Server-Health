/** Sign-in illustration: bars rising from red to green with a soft reflection, growing one after another. Decorative only. */

export function RisingBars({ className = "" }: { className?: string }) {
  const n = 15, x0 = 30, x1 = 570, bw = (x1 - x0) / n;
  const bars = Array.from({ length: n }, (_, i) => {
    const t = i / (n - 1);
    const h = 34 + t * 130 + ((i * 37) % 5) * 7 - (i === 4 || i === 10 ? 24 : 0);
    const r = Math.round(235 - t * 200), g = Math.round(55 + t * 150), b = Math.round(50 - t * 10);
    return { x: x0 + i * bw + bw * 0.12, w: bw * 0.76, h, col: `rgb(${r},${g},${b})` };
  });
  return (
    <svg viewBox="0 128 600 280" className={className} aria-hidden>
      <defs>
        <linearGradient id="bb-refl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#fff" stopOpacity=".38" /><stop offset="1" stopColor="#fff" stopOpacity="0" /></linearGradient>
        <mask id="bb-mask"><rect x="0" y="330" width="600" height="90" fill="url(#bb-refl)" /></mask>
      </defs>
      <g>
        {bars.map((b, i) => (
          <rect key={i} className="ma-candle" style={{ animationDelay: `${0.15 + i * 0.06}s`, transformOrigin: `${b.x}px 330px` }}
            x={b.x} y={330 - b.h} width={b.w} height={b.h} rx="3" fill={b.col} />
        ))}
      </g>
      <g mask="url(#bb-mask)"><g transform="translate(0 660) scale(1 -1)">
        {bars.map((b, i) => <rect key={i} className="ma-candle" style={{ animationDelay: `${0.15 + i * 0.06}s`, transformOrigin: `${b.x}px 330px` }} x={b.x} y={330 - b.h} width={b.w} height={b.h} rx="3" fill={b.col} />)}
      </g></g>
      <line x1="20" x2="580" y1="330.5" y2="330.5" stroke="rgba(255,255,255,.18)" />
    </svg>
  );
}
