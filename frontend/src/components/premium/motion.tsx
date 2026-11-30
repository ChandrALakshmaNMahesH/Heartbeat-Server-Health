import { useEffect, useRef, useState } from "react";

const reduced = () => { try { return !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };

/** Numbers count up the first time they appear, then glide to new values. */
export function CountUp({ to, ms = 700 }: { to: number; ms?: number }) {
  const [n, setN] = useState(reduced() ? to : 0);
  const cur = useRef(n);
  useEffect(() => {
    if (reduced()) { setN(to); cur.current = to; return; }
    const from = cur.current, t0 = performance.now();
    let raf = 0;
    const step = (t: number) => {
      const p = Math.min((t - t0) / ms, 1), v = Math.round(from + (to - from) * (1 - Math.pow(1 - p, 3)));
      cur.current = v; setN(v);
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to, ms]);
  return <>{n}</>;
}

/** True for a moment after `value` changes (not on first render): used to flash a card when its status flips. */
export function useFlash(value: unknown, ms = 2200) {
  const first = useRef(true), prev = useRef(value);
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (first.current) { first.current = false; prev.current = value; return; }
    if (prev.current === value) return;
    prev.current = value;
    setOn(true);
    const t = setTimeout(() => setOn(false), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return on;
}
