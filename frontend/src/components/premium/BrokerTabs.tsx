import { NavLink } from "react-router-dom";
import { Activity, Gauge, LayoutGrid, Users } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import type { LiveBroker } from "@/live/types";

/** Overview | Heartbeat | Server Health | Logs switch shown on a broker's pages. */
export function BrokerTabs({ broker }: { broker: LiveBroker }) {
  const { can } = useAuth();
  const health = can("server_health.read") && ((broker.servers ?? 0) > 0 || can("settings.manage"));
  const base = `/broker/${encodeURIComponent(broker.code)}`;
  const cls = ({ isActive }: { isActive: boolean }) =>
    `flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-[13px] font-semibold transition ${isActive ? "bg-pm-surface text-pm-text shadow-sm" : "text-pm-muted hover:text-pm-text"}`;
  return (
    <nav className="flex max-w-full overflow-x-auto rounded-xl bg-pm-surface2 p-1 [scrollbar-width:none]" aria-label="Broker views">
      <NavLink to={base} end className={cls} data-testid="tab-overview"><LayoutGrid className="h-4 w-4" />Overview</NavLink>
      <NavLink to={`${base}/heartbeat`} className={cls} data-testid="tab-heartbeat"><Activity className="h-4 w-4" />Heartbeat</NavLink>
      {health && <NavLink to={`${base}/servers`} className={cls} data-testid="tab-servers"><Gauge className="h-4 w-4" />Server Health</NavLink>}
      {can("logs.read") && <NavLink to={`${base}/clients`} className={cls} data-testid="tab-clients"><Users className="h-4 w-4" />Logs</NavLink>}
    </nav>
  );
}
