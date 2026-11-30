import { memo, type ReactNode } from "react";
import { CountUp } from "@/components/premium/motion";

const TONES = {
  accent: { ic: "bg-pm-accentbg text-pm-accent", val: "text-pm-text", ring: "ring-pm-accent" },
  ok: { ic: "bg-pm-okbg text-pm-ok", val: "text-pm-ok", ring: "ring-pm-ok" },
  bad: { ic: "bg-pm-badbg text-pm-bad", val: "text-pm-bad", ring: "ring-pm-bad" },
  unk: { ic: "bg-pm-unkbg text-pm-unk", val: "text-pm-text", ring: "ring-pm-unk" },
};

/** Summary box. With onClick it becomes a filter button (active = currently filtered by it). */
export const StatTile = memo(function StatTile({ icon, value, label, tone = "accent", onClick, active, hint }: {
  icon: ReactNode; value: ReactNode; label: string; tone?: keyof typeof TONES;
  onClick?: () => void; active?: boolean; hint?: string;
}) {
  const t = TONES[tone];
  const body = (
    <>
      <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl sm:h-14 sm:w-14 [&>svg]:h-6 [&>svg]:w-6 sm:[&>svg]:h-7 sm:[&>svg]:w-7 ${t.ic}`}>{icon}</div>
      <div className="min-w-0">
        <div className={`font-display text-[26px] font-[680] leading-none tabular-nums tracking-[-0.02em] sm:text-[32px] ${t.val}`}>{typeof value === "number" ? <CountUp to={value} /> : value}</div>
        <div className="mt-1.5 text-[12.5px] font-medium leading-tight text-pm-muted sm:text-[13.5px]">{label}</div>
      </div>
      <div className={`pointer-events-none absolute -bottom-12 -right-12 h-32 w-32 rounded-full opacity-[0.35] blur-2xl ${t.ic}`} />
      {active && <span className={`absolute right-3 top-3 rounded-md px-1.5 py-0.5 text-[10.5px] font-bold uppercase tracking-wide ${t.ic}`}>Filtered</span>}
    </>
  );
  const base = "pm-card relative flex items-center gap-3 overflow-hidden p-4 sm:gap-4 sm:p-5";
  if (!onClick) return <div className={base} data-testid={`tile-${label}`}>{body}</div>;
  return (
    <button type="button" onClick={onClick} aria-pressed={!!active} title={hint ?? `Show ${label}`} data-testid={`tile-${label}`}
      className={`${base} pm-card-hover w-full cursor-pointer text-left transition focus:outline-none focus-visible:ring-2 ${t.ring} ${active ? `ring-2 ${t.ring}` : ""}`}>
      {body}
    </button>
  );
});
