import { LayoutGrid, Rows3 } from "lucide-react";

export type ViewMode = "cards" | "list";

const KEY = "pm.view";
export function loadView(): ViewMode {
  try { return localStorage.getItem(KEY) === "list" ? "list" : "cards"; } catch { return "cards"; }
}
export function saveView(v: ViewMode) {
  try { localStorage.setItem(KEY, v); } catch { /* private window: not remembered */ }
}

/** Cards / List switch. The choice is remembered in this browser. */
export function ViewToggle({ view, onView }: { view: ViewMode; onView: (v: ViewMode) => void }) {
  const opt = (v: ViewMode, label: string, Icon: typeof Rows3) => (
    <button type="button" onClick={() => { saveView(v); onView(v); }} aria-pressed={view === v} data-testid={`view-${v}`}
      className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-semibold transition ${view === v ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted hover:text-pm-text"}`}>
      <Icon className="h-4 w-4" />{label}
    </button>
  );
  return (
    <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="View">
      {opt("cards", "Cards", LayoutGrid)}{opt("list", "List", Rows3)}
    </div>
  );
}
