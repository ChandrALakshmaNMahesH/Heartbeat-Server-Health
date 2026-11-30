import { openRequest } from "@/components/premium/Requests";
import { useAuth } from "@/contexts/AuthContext";
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";
import { Activity, ArrowRight, FileText, Gauge, Server } from "lucide-react";
import { BrokerTabs } from "@/components/premium/BrokerTabs";
import { useFetch } from "@/hooks/useApi";
import { useLive } from "@/layouts/PremiumLayout";
import { Elapsed, useNow } from "@/live/time";
import { ActionNeeded, Meter, SessionStrip, clock, session, v, worst, type Alert, type Note, type SrvResp } from "@/pages/premium/HomePage";


/** One broker's own overview: its heartbeat and its server health side by side, then the dedicated pages. */
export default function BrokerHomePage() {
  const { code = "" } = useParams();
  const { brokers, apps, ready, tz, esStatus, worker } = useLive();
  const now = useNow();
  const b = brokers.find((x) => x.code === decodeURIComponent(code));
  const canSH = useAuth().can("server_health.read");
  const srv = useFetch<SrvResp>(b && canSH ? `/brokers/${b.id}/server-health` : null, { range: "1h" }, 30_000);
  const alerts = useFetch<{ items: Alert[] }>("/resource-alerts", {}, 30_000);
  const notes = useFetch<{ items: Note[] }>("/notifications", b ? { broker: b.code } : {}, 60_000);
  const mine = useMemo(() => (b ? apps.filter((a) => a.broker_id === b.id && a.status !== "DISABLED") : [])
    .sort((x, y) => (x.status === "DOWN" ? 0 : 1) - (y.status === "DOWN" ? 0 : 1) || x.name.localeCompare(y.name)), [apps, b]);
  if (!b) return !ready ? <div className="py-20 text-center text-pm-muted">Loading…</div> : <div className="pm-card mx-auto max-w-lg p-10 text-center text-pm-muted">Broker not found.</div>;
  const down = mine.filter((a) => a.status === "DOWN");
  const up = mine.filter((a) => a.status === "UP").length;
  const servers = srv.data?.servers ?? [];
  const sDown = servers.filter((s) => !s.up);
  const hot = (alerts.data?.items ?? []).filter((a) => (a.broker_code ?? "").toUpperCase() === b.code.toUpperCase() && a.metric !== "status");
  const { min, sec, weekday } = clock(now, tz);
  const sess = session(min, weekday, sec);
  const base = `/broker/${encodeURIComponent(b.code)}`;
  const headline = down.length ? `${down.length} of ${mine.length} application${mine.length > 1 ? "s" : ""} stopped.`
    : mine.length ? `All ${mine.length} applications are running.` : "No applications yet.";
  return (
    <div className="mx-auto max-w-[1400px]" data-testid="broker-home">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div className="text-[12.5px] text-pm-muted"><Link to="/" className="hover:text-pm-accent">Overview</Link> / {b.name}</div>
        <BrokerTabs broker={b} />
      </div>
      <section className="ma-deck relative overflow-hidden rounded-[28px] px-5 pb-6 pt-6 sm:px-9 sm:pb-8 sm:pt-8" data-testid="deck">
        <div className="relative flex flex-wrap items-center justify-between gap-x-6 gap-y-2 text-[13.5px]" style={{ color: v("muted") }}>
          <span className="font-display text-[22px] font-[650] tracking-[-0.01em]" style={{ color: v("text") }}>{b.name}</span>
          <span className="inline-flex items-center gap-2 font-semibold tabular-nums" style={{ color: sess.tone === "open" ? v("ok") : sess.tone === "pre" ? v("warn") : v("muted") }}>
            <span className={`h-2 w-2 rounded-full ${sess.tone === "open" ? "ma-blink" : ""}`} style={{ background: "currentColor" }} />{sess.label}</span>
        </div>
        <h1 className="relative mt-4 max-w-[24ch] font-display text-[32px] font-[650] leading-[1.05] tracking-[-0.02em] sm:text-[46px]" style={{ color: v("text") }} data-testid="headline">{headline}</h1>
        <p className="relative mt-3 text-[15px]" style={{ color: v("soft") }}>
          {up} running, {down.length} stopped. {servers.length ? `${servers.length - sDown.length} of ${servers.length} server${servers.length > 1 ? "s" : ""} up${hot.length ? `, ${hot.length} reading${hot.length > 1 ? "s" : ""} above the alert line` : ", all within limits"}.` : "No servers linked to this broker yet."}
        </p>
        <SessionStrip min={min} weekend={weekday === 0 || weekday === 6} />

        <div className="relative mt-8 grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Heartbeat */}
          <Link to={`${base}/heartbeat`} className="group rounded-[20px] p-5 transition hover:-translate-y-0.5" style={{ border: `1px solid ${v("line")}`, background: v("lane-open") }} data-testid="card-heartbeat">
            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex items-center gap-2 font-display text-[20px] font-[650]" style={{ color: v("text") }}><Activity className="h-5 w-5" />Heartbeat</span>
              <span className="inline-flex items-center gap-1 text-[13px] font-semibold" style={{ color: v("muted") }}>Open <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" /></span>
            </div>
            <div className="mt-3 flex flex-wrap gap-[7px]">{mine.map((a) => <i key={a.id} title={a.name} className={`ma-dot ${a.status === "UP" ? "ma-dot-up" : a.status === "DOWN" ? "ma-dot-down" : "ma-dot-unk"}`} />)}</div>
            <ul className="mt-4 grid gap-1.5">
              {mine.slice(0, 7).map((a) => (
                <li key={a.id} className="flex items-center gap-3 text-[13px]">
                  <i className={`ma-dot !h-2.5 !w-2.5 ${a.status === "UP" ? "ma-dot-up" : a.status === "DOWN" ? "ma-dot-down" : "ma-dot-unk"}`} />
                  <span className="min-w-0 flex-1 truncate font-semibold" style={{ color: v("text") }}>{a.name}</span>
                  <span className="shrink-0 text-[12px]" style={{ color: a.status === "DOWN" ? v("bad") : v("muted") }}>
                    {a.status === "DOWN" ? <>stopped <Elapsed since={a.last_status_change_at} /></> : a.status === "UP" ? <>beat <Elapsed since={a.last_heartbeat_at} /></> : "not reporting yet"}</span>
                </li>
              ))}
              {mine.length > 7 && <li className="text-[12.5px]" style={{ color: v("muted") }}>and {mine.length - 7} more</li>}
            </ul>
          </Link>
          {/* Server health */}
          <Link to={`${base}/servers`} className="group rounded-[20px] p-5 transition hover:-translate-y-0.5" style={{ border: `1px solid ${v("line")}`, background: v("lane-open") }} data-testid="card-servers">
            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex items-center gap-2 font-display text-[20px] font-[650]" style={{ color: v("text") }}><Gauge className="h-5 w-5" />Server Health</span>
              <span className="inline-flex items-center gap-1 text-[13px] font-semibold" style={{ color: v("muted") }}>Open <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" /></span>
            </div>
            {!canSH ? <p className="mt-4 text-[13.5px]" style={{ color: v("muted") }}>Server Health needs your admin's approval. <button type="button" className="font-semibold underline" style={{ color: v("text") }} onClick={(e) => { e.preventDefault(); openRequest({ kind: "PERMISSION", permission: "server_health" }); }}>Ask for access</button></p>
            : !servers.length ? <p className="mt-4 text-[13.5px]" style={{ color: v("muted") }}>{srv.data ? "No servers are linked to this broker. An administrator links them in Server Health Setup." : "Reading Prometheus…"}</p> : (
              <>
                <div className="mt-3 flex gap-3">
                  <Meter label="CPU (busiest)" p={worst(servers.map((s) => s.cpu_pct))} />
                  <Meter label="RAM (busiest)" p={worst(servers.map((s) => s.memory?.used_pct))} />
                  <Meter label="Disk (fullest)" p={worst(servers.flatMap((s) => s.disks.map((d) => d.used_pct)))} />
                </div>
                <ul className="mt-4 grid gap-3">
                  {servers.map((s) => (
                    <li key={s.id} className="rounded-xl px-3 py-2.5" style={{ border: `1px solid ${v("line")}` }}>
                      <div className="mb-1.5 flex items-center justify-between gap-2 text-[13.5px]">
                        <span className="inline-flex min-w-0 items-center gap-1.5 truncate font-semibold" style={{ color: v("text") }}><Server className="h-4 w-4 opacity-70" />{s.name}</span>
                        <span className="text-[12px] font-bold" style={{ color: s.up ? v("ok") : v("bad") }}>{s.up ? "Up" : "Not reporting"}</span>
                      </div>
                      <div className="flex flex-wrap gap-3"><Meter label="CPU" p={s.cpu_pct} /><Meter label="RAM" p={s.memory?.used_pct} />{s.disks.map((d) => <Meter key={d.name} label={`Disk ${d.name}`} p={d.used_pct} />)}</div>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Link>
        </div>
        <Link to={`${base}/clients`} className="relative mt-4 flex items-center justify-between gap-3 rounded-[16px] px-5 py-3.5 text-[14px] font-semibold" style={{ border: `1px solid ${v("line")}`, color: v("text") }} data-testid="card-logs">
          <span className="inline-flex items-center gap-2"><FileText className="h-5 w-5" />Logs — by client code and general logs</span><ArrowRight className="h-4 w-4" /></Link>
      </section>
      <ActionNeeded tz={tz} esDown={esStatus === "DOWN"} workerOff={worker !== "RUNNING"} brokers={[b]} down={down}
        srvDown={servers.filter((s) => !s.up)} hot={hot} notes={(notes.data?.items ?? []).filter((n) => n.kind !== "REPORT" && n.kind !== "TEST").slice(0, 4)} />
    </div>
  );
}
