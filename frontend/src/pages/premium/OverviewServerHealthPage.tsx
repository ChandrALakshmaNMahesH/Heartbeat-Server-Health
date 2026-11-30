import { AskAccess } from "@/components/premium/Requests";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ServerCog, Settings2 } from "lucide-react";
import { OverviewTabs } from "@/components/premium/OverviewTabs";
import { useFetch } from "@/hooks/useApi";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { ServerHealthBody, type ServerResp } from "@/pages/premium/ServerHealthPage";

/** Overview / Server Health: every server the user may see, grouped by broker. */
export default function OverviewServerHealthPage() {
  const { can } = useAuth();
  return can("server_health.read") ? <OverviewServerHealthPageInner /> : <AskAccess grant="server_health" what="Server Health" />;
}

function OverviewServerHealthPageInner() {
  const { brokers } = useLive();
  const { can } = useAuth();
  const [range, setRange] = useState("1h");
  const f = useFetch<ServerResp>("/server-health", { range }, 15_000);
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">Overview <span className="font-medium text-pm-accent">/ Server Health</span></h1>
          <p className="mt-1 text-[13.5px] text-pm-muted">All servers across brokers, read from Prometheus. Panels start minimised — open the one you need.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {can("settings.manage") && (
            <Link to="/servers/setup" data-testid="open-setup" className="flex items-center gap-1.5 rounded-xl border border-pm-border px-3 py-2 text-[13px] font-semibold text-pm-text hover:border-pm-accent hover:text-pm-accent">
              <Settings2 className="h-4 w-4" />Server Health Setup{f.data?.unlinked ? <span className="rounded-md bg-pm-badbg px-1.5 text-[11px] font-bold text-pm-bad">{f.data.unlinked} not linked</span> : null}
            </Link>
          )}
          <OverviewTabs />
        </div>
      </div>
      <ServerHealthBody {...f} range={range} setRange={setRange} brokers={brokers} empty={
        <div className="pm-card flex flex-col items-center px-6 py-14 text-center">
          <ServerCog className="mb-3 h-10 w-10 text-pm-accent" />
          <div className="text-[17px] font-bold text-pm-text">No servers to show yet</div>
          <p className="mt-1 max-w-md text-[13.5px] text-pm-muted">{can("settings.manage") ? "Prometheus has no server with the Windows or Linux exporter yet. Server Health Setup explains how to add one." : "No servers are linked to the brokers you can see."}</p>
          {can("settings.manage") && <Link to="/servers/setup" className="mt-4 font-semibold text-pm-accent">Open Server Health Setup →</Link>}
        </div>} />
    </div>
  );
}
