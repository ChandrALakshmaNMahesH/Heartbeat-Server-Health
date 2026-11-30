import { NavLink } from "react-router-dom";
import { Activity, Gauge, LayoutGrid } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";

/** Summary | Heartbeat | Server Health switch on the Overview (all brokers). */
export function OverviewTabs() {
  const { can } = useAuth();
  const cls = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition ${isActive ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted hover:text-pm-text"}`;
  return (
    <nav className="flex rounded-xl bg-pm-surface2 p-1" aria-label="Overview views">
      <NavLink to="/" end className={cls} data-testid="ov-tab-summary"><LayoutGrid className="h-4 w-4" />Summary</NavLink>
      <NavLink to="/heartbeat" end className={cls} data-testid="ov-tab-heartbeat"><Activity className="h-4 w-4" />Heartbeat</NavLink>
      {can("server_health.read") && <NavLink to="/servers" end className={cls} data-testid="ov-tab-servers"><Gauge className="h-4 w-4" />Server Health</NavLink>}
    </nav>
  );
}
