import { useEffect, useState } from "react";
import { Candles } from "@/components/premium/Candles";

const KEY = "ma.intro.shown";

/** Opening logo reveal, once per browser session (after sign-in), about 4.5 seconds: market candles rise across a dark stage and a glowing price line
 *  races over them; once they have finished, the Modern Algos mark bursts in on its own (no tile), lit by a soft glow so its blue stays visible on the dark stage on a white badge (so its green and blue never blend into the stage), the name tracks in with a light sweep, then the stage
 *  lifts away. Click or Esc skips it; it never plays when the system asks for reduced motion. */
export function Intro() {
  const [show, setShow] = useState(() => {
    try {
      if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;
      return !sessionStorage.getItem(KEY);
    } catch { return false; }
  });
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    if (!show) return;
    try { sessionStorage.setItem(KEY, "1"); } catch { /* private mode: plays again next time */ }
    const t1 = setTimeout(() => setLeaving(true), 3900);
    const t2 = setTimeout(() => setShow(false), 4500);
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setLeaving(true); setTimeout(() => setShow(false), 500); } };
    window.addEventListener("keydown", esc);
    return () => { clearTimeout(t1); clearTimeout(t2); window.removeEventListener("keydown", esc); };
  }, [show]);
  if (!show) return null;
  return (
    <div className={`ma-intro ${leaving ? "ma-intro-leave" : ""}`} role="presentation" data-testid="intro"
      onClick={() => { setLeaving(true); setTimeout(() => setShow(false), 500); }}>
      <div className="ma-intro-grid" />
      <Candles className="ma-intro-candles" n={44} step={0.028} delay={0.1} seed={5} trace />
      <div className="ma-intro-flash" />
      <div className="ma-intro-center" aria-label="Modern Algos">
        <span className="ma-intro-ring" /><span className="ma-intro-ring ma-intro-ring2" />
        <div className="ma-intro-badge"><img src="/brand/modern-algos-mark.png" alt="" className="ma-intro-mark" width={120} height={120} /></div>
      </div>
      <span className="ma-intro-skip">Click or press Esc to skip</span>
    </div>
  );
}
