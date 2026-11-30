import { useEffect, useState } from "react";
import { AlertTriangle, BellRing, ChevronDown, ChevronRight, FileText, HeartPulse, Mail, MailPlus, MailWarning, Pencil, Power, Save, Send, Trash2, X, CheckCircle2 } from "lucide-react";
import { StatTile } from "@/components/premium/StatTile";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtStamp } from "@/live/time";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";
import { EmailChips } from "@/components/premium/EmailChips";
import { Stepper, Thresholds, TimeChips, TimeWindow, Toggle } from "@/components/premium/Controls";

interface Item { id: number; kind: string; severity: string | null; broker_code: string | null; audience: string; subject: string;
  recipients: string[]; status: string; error: string | null; created_at: string; sent_at: string | null }
interface OpenAlert { server: string; broker_code: string | null; metric: string; item: string | null; value: number | null; level: string; since: string | null; peak: number | null }
interface Config { mail: { configured: boolean; sender: string | null; security: string }; timezone: string;
  settings: Record<string, unknown>; old_notifier: "active" | "inactive" | "unknown" }

const KIND: Record<string, [string, string]> = {
  REPORT: ["Report", "bg-pm-accentbg text-pm-accent"], ALERT: ["Alert", "bg-pm-badbg text-pm-bad"],
  RESOLVED: ["Resolved", "bg-pm-okbg text-pm-ok"], TEST: ["Test", "bg-pm-surface2 text-pm-muted"],
  REQUEST: ["Request", "bg-pm-accentbg text-pm-accent"],
  "HEARTBEAT/DOWN": ["Heartbeat missing", "bg-pm-badbg text-pm-bad"], "HEARTBEAT/RECOVERED": ["Heartbeat restored", "bg-pm-okbg text-pm-ok"],
};
const kindOf = (n: { kind: string; severity: string | null }) => KIND[n.kind === "HEARTBEAT" ? `HEARTBEAT/${n.severity}` : n.kind] ?? [n.kind, ""];
const STATUS: Record<string, [string, string]> = {
  SENT: ["Sent", "text-pm-ok"], FAILED: ["Failed", "text-pm-bad"], NO_RECIPIENTS: ["No recipients", "text-amber-700 dark:text-amber-400"],
  MAIL_NOT_CONFIGURED: ["Mail not set up", "text-amber-700 dark:text-amber-400"], PENDING: ["Pending", "text-pm-muted"],
  SWITCHED_OFF: ["Switched off", "text-pm-muted"],
};
const METRIC: Record<string, string> = { cpu: "CPU", memory: "Memory", pagefile: "Page file", cache: "Cache", disk: "Disk", status: "Server status" };

/** Reports & Alerts: what was sent, what is above the threshold now, and (admins) mail, recipients and timings. */
export default function ReportsAlertsPage() {
  const { can } = useAuth();
  const admin = can("settings.manage");
  const { tz } = useLive();
  const [kind, setKind] = useState("");
  const [view, setView] = useState<number | null>(null);
  const hist = useFetch<{ total: number; items: Item[] }>("/notifications", { kind: kind || undefined, page_size: 100 }, 30_000);
  const open = useFetch<{ items: OpenAlert[] }>("/resource-alerts", {}, 30_000);
  const items = hist.data?.items ?? [];
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6">
        <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">Reports <span className="font-medium text-pm-accent">&amp; Alerts</span></h1>
        <p className="mt-1 text-[13.5px] text-pm-muted">Heartbeat missing / restored emails, resource alerts when a server stays above the threshold, and the scheduled Server Health reports. Everything sent is kept here.</p>
      </div>
      <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatTile icon={<BellRing />} value={open.data?.items.length ?? "—"} label="Open resource alerts" tone={open.data?.items.length ? "bad" : "unk"} />
        <StatTile icon={<HeartPulse />} value={items.filter((i) => i.kind === "HEARTBEAT" && i.severity === "DOWN").length} label="Heartbeat missing (latest 100)" tone={items.some((i) => i.kind === "HEARTBEAT" && i.severity === "DOWN") ? "bad" : "unk"} />
        <StatTile icon={<AlertTriangle />} value={items.filter((i) => i.kind === "ALERT").length} label="Resource alerts (latest 100)" tone={items.some((i) => i.kind === "ALERT") ? "bad" : "unk"} />
        <StatTile icon={<FileText />} value={items.filter((i) => i.kind === "REPORT").length} label="Reports (latest 100)" />
      </div>

      {admin && <AdminSetup />}

      <section className="pm-card mb-6 p-4 sm:p-6" data-testid="open-alerts">
        <h2 className="mb-3 text-[17px] font-bold text-pm-text">Above the threshold now</h2>
        {!open.data ? <p className="text-[13px] text-pm-muted">Loading…</p> : !open.data.items.length ? (
          <p className="flex items-center gap-2 text-[13.5px] text-pm-ok"><CheckCircle2 className="h-4 w-4" />All monitored resources are below the threshold.</p>
        ) : (
          <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-[13px]">
            <thead><tr className="text-left text-[12px] text-pm-muted">{["Level", "Server", "Broker", "Resource", "Now", "Highest", "Since"].map((h) => <th key={h} className="px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
            <tbody>{open.data.items.map((a, i) => (
              <tr key={i} className="border-t border-pm-border">
                <td className="px-3 py-2"><Level l={a.level} /></td>
                <td className="px-3 py-2 font-semibold text-pm-text">{a.server}</td>
                <td className="px-3 py-2 text-pm-muted">{a.broker_code || "—"}</td>
                <td className="px-3 py-2 text-pm-text">{METRIC[a.metric] || a.metric}{a.item ? ` ${a.item}` : ""}</td>
                <td className="px-3 py-2 font-bold tabular-nums text-pm-text">{a.value == null ? (a.metric === "status" ? "not reporting" : "—") : `${Math.round(a.value)}%`}</td>
                <td className="px-3 py-2 tabular-nums text-pm-muted">{a.peak == null ? "—" : `${Math.round(a.peak)}%`}</td>
                <td className="px-3 py-2 text-pm-muted">{fmtStamp(a.since, tz)}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </section>

      <section className="pm-card p-4 sm:p-6" data-testid="history">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-[17px] font-bold text-pm-text">History</h2>
          <div className="flex rounded-xl bg-pm-surface2 p-1" role="group" aria-label="Type">
            {[["", "All"], ["HEARTBEAT", "Heartbeat"], ["ALERT", "Alerts"], ["RESOLVED", "Resolved"], ["REPORT", "Reports"], ["REQUEST", "Requests"]].map(([k, l]) => (
              <button key={k} onClick={() => setKind(k)} aria-pressed={kind === k}
                className={`rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${kind === k ? "bg-pm-accent text-white" : "text-pm-muted hover:text-pm-text"}`}>{l}</button>
            ))}
          </div>
        </div>
        {!items.length ? <p className="py-8 text-center text-[13.5px] text-pm-muted">Nothing here yet.</p> : (
          <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-[13px]">
            <thead><tr className="text-left text-[12px] text-pm-muted">{["Time", "Type", "Subject", "To", "Status"].map((h) => <th key={h} className="px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
            <tbody>{items.map((n) => {
              const [kl, kc] = kindOf(n); const [sl, sc] = STATUS[n.status] ?? [n.status, ""];
              return (
                <tr key={n.id} className="cursor-pointer border-t border-pm-border hover:bg-pm-surface2" onClick={() => setView(n.id)} data-testid={`hist-${n.id}`}>
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums text-pm-muted">{fmtStamp(n.created_at, tz)}</td>
                  <td className="px-3 py-2"><span className={`whitespace-nowrap rounded-md px-2 py-0.5 text-[11.5px] font-bold ${kc}`}>{kl}</span></td>
                  <td className="px-3 py-2 font-medium text-pm-text">{n.subject}</td>
                  <td className="px-3 py-2 text-pm-muted">{n.recipients.length ? `${n.recipients.length} recipient${n.recipients.length > 1 ? "s" : ""}` : "—"}</td>
                  <td className={`whitespace-nowrap px-3 py-2 font-semibold ${sc}`} title={n.error || undefined}>{sl}</td>
                </tr>);
            })}</tbody>
          </table></div>
        )}
      </section>
      {view !== null && <Preview id={view} onClose={() => setView(null)} />}
    </div>
  );
}

function Level({ l }: { l: string }) {
  const c = l === "CRITICAL" ? "bg-pm-badbg text-pm-bad" : "bg-amber-500/15 text-amber-800 dark:text-amber-400";
  return <span className={`rounded-md px-2 py-0.5 text-[11.5px] font-extrabold ${c}`}>{l}</span>;
}

/** The email exactly as sent, in a sandboxed frame. */
function Preview({ id, onClose }: { id: number; onClose: () => void }) {
  const { data } = useFetch<Item & { body_html: string }>(`/notifications/${id}`);
  const { tz } = useLive();
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3" onClick={onClose} role="dialog" aria-modal="true" data-testid="preview">
      <div className="flex max-h-[92vh] w-full max-w-[820px] flex-col overflow-hidden rounded-2xl bg-pm-surface shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 border-b border-pm-border px-5 py-3">
          <div className="min-w-0">
            <div className="truncate text-[15px] font-bold text-pm-text">{data?.subject ?? "…"}</div>
            {data && <div className="text-[12.5px] text-pm-muted">{fmtStamp(data.created_at, tz)} · to {data.recipients.filter((x) => !x.startsWith("cc:")).join(", ") || "nobody"}{data.recipients.some((x) => x.startsWith("cc:")) ? ` · cc ${data.recipients.filter((x) => x.startsWith("cc:")).map((x) => x.slice(3)).join(", ")}` : ""} · {STATUS[data.status]?.[0] ?? data.status}{data.error ? ` — ${data.error}` : ""}</div>}
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"><X className="h-5 w-5" /></button>
        </div>
        {data && <iframe title="Email" sandbox="" srcDoc={data.body_html} className="h-[70vh] w-full bg-white" />}
      </div>
    </div>
  );
}

function AdminSetup() {
  const { brokers, apps } = useLive();
  const { data, reload } = useFetch<Config>("/notify/config");
  const [off, setOff] = useState<Record<string, string[]>>({});
  const [appsOff, setAppsOff] = useState<string[]>([]);
  const [openBroker, setOpenBroker] = useState<string | null>(null);
  const [s, setS] = useState<Record<string, string>>({});
  const [testTo, setTestTo] = useState("");
  const { busy, run } = useAction();
  useEffect(() => {
    if (!data) return;
    const st = data.settings;
    setS({ times: String(st["reports.times"] ?? ""),
      warn: String(st["alerts.warning_pct"]), crit: String(st["alerts.critical_pct"]), sustain: String(st["alerts.sustain_minutes"]),
      repeat: String(st["alerts.repeat_hours"]), reports: String(st["reports.enabled"]), alerts: String(st["alerts.enabled"]), down: String(st["alerts.server_down"]),
      hb: String(st["heartbeat_mail.enabled"]), grace: String(st["heartbeat_mail.grace_seconds"]), hours: String(st["notify.hours"] ?? "08:30-18:30") });
    setOff(Object.fromEntries(Object.entries((st["notify.off"] as Record<string, string>) || {}).map(([k, v]) => [k, v.split(",")])));
    setAppsOff(((st["heartbeat_mail.apps_off"] as string[]) || []).map(String));
  }, [data]);
  if (!data) return null;
  async function save() {
    const ok = await run(async () => {
      const put = (k: string, v: unknown) => api.put(`/settings/${k}`, { value: v });
      await put("reports.times", s.times);
      await put("reports.enabled", s.reports === "true");
      await put("alerts.enabled", s.alerts === "true");
      await put("alerts.server_down", s.down === "true");
      await put("heartbeat_mail.enabled", s.hb === "true");
      await put("heartbeat_mail.grace_seconds", Number(s.grace) || 30);
      await put("notify.off", Object.fromEntries(Object.entries(off).filter(([, v]) => v.length).map(([k, v]) => [k, v.join(",")])));
      await put("heartbeat_mail.apps_off", appsOff);
      await put("notify.hours", s.hours);
      for (const [k, key] of [["warn", "alerts.warning_pct"], ["crit", "alerts.critical_pct"], ["sustain", "alerts.sustain_minutes"], ["repeat", "alerts.repeat_hours"]]) await put(key, Number(s[k]));
      return true;
    }, "Saved");
    if (ok) void reload();
  }
  return (
    <section className="pm-card mb-6 p-4 sm:p-6" data-testid="setup">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[17px] font-bold text-pm-text">Setup (administrators)</h2>
        <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy} onClick={() => void save()} data-testid="save-setup"><Save className="h-4 w-4" />Save</button>
      </div>
      <div className={`mb-5 flex flex-wrap items-center gap-3 rounded-xl px-4 py-3 text-[13.5px] ${data.mail.configured ? "bg-pm-okbg text-pm-ok" : "bg-amber-500/10 text-amber-600"}`} data-testid="mail-status">
        {data.mail.configured ? <Mail className="h-4 w-4" /> : <MailWarning className="h-4 w-4" />}
        <span className="flex-1 font-semibold">{data.mail.configured ? `Mail is set up — sending as ${data.mail.sender}` : "Mail is not set up yet: add SMTP_HOST, SMTP_PORT, SMTP_FROM (and SMTP_USERNAME / SMTP_PASSWORD) to the server's .env and restart the platform. Until then everything is kept here only."}</span>
        <span className="w-full sm:w-56"><input className={`${pmInput} h-9`} placeholder="Test to (optional)" value={testTo} onChange={(e) => setTestTo(e.target.value)} aria-label="Send test email to" /></span>
        <button className={`${pmBtn} h-9 border border-current`} disabled={busy} onClick={() => void run(() => api.post("/notify/test", { to: testTo || null }), "Test email processed — see History")}><Send className="h-4 w-4" />Send test email</button>
      </div>
      <Switches s={s} setS={setS} off={off} setOff={setOff} appsOff={appsOff} setAppsOff={setAppsOff}
        openBroker={openBroker} setOpenBroker={setOpenBroker} brokers={brokers} apps={apps} oldNotifier={data.old_notifier} />
      <EmailAlerts list={(data.settings["notify.rules"] as Rule[]) || []} brokers={brokers} onSaved={() => void reload()} />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="lg:col-span-2">
          <h3 className="mb-3 text-[14px] font-bold text-pm-text">When</h3>
          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <div className="xl:col-span-2"><Toggle on={s.down === "true"} onChange={(v) => setS({ ...s, down: String(v) })} label="Alert when a server stops reporting" hint="One email when a server stops sending its readings to Prometheus, one when it is back" /></div>
            <div>
              <span className="ctl-field-label">Send heartbeat emails and alerts between</span>
              <TimeWindow value={s.hours ?? "08:30-18:30"} onChange={(v) => setS({ ...s, hours: v })} />
              <span className="ctl-field-hint">Outside these hours nothing is emailed (it is still recorded). Green stripes: market hours.</span>
            </div>
            <div>
              <span className="ctl-field-label">Server Health report times ({data.timezone === "Asia/Kolkata" ? "IST" : data.timezone})</span>
              <TimeChips value={s.times ?? ""} onChange={(v) => setS({ ...s, times: v })} />
              <span className="ctl-field-hint">One report per broker and one combined report at each time.</span>
            </div>
            <div className="xl:col-span-2">
              <span className="ctl-field-label">Resource alert levels (CPU, memory, page file, cache, every drive)</span>
              <Thresholds warn={Number(s.warn)} crit={Number(s.crit)} onChange={(w, c) => setS({ ...s, warn: String(w), crit: String(c) })} />
            </div>
            <div>
              <span className="ctl-field-label">Send the alert when it stays above for</span>
              <Stepper label="minutes" unit={Number(s.sustain) === 1 ? "minute" : "minutes"} value={Number(s.sustain)} min={1} max={120} presets={[1, 5, 15]} onChange={(v) => setS({ ...s, sustain: String(v) })} />
              <span className="ctl-field-hint">Ignores short spikes shorter than this.</span>
            </div>
            <div>
              <span className="ctl-field-label">Reminder while it stays high, every</span>
              <Stepper label="hours" unit={Number(s.repeat) === 1 ? "hour" : "hours"} value={Number(s.repeat)} min={1} max={72} presets={[1, 4, 24]} onChange={(v) => setS({ ...s, repeat: String(v) })} />
              <span className="ctl-field-hint">After the first email, how often to remind.</span>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} disabled={busy} onClick={() => void run(() => api.post("/reports/send-now", { target: "ADMIN" }), "Report processed — see History")}><FileText className="h-4 w-4" />Send combined report now</button>
          </div>
        </div>
      </div>
    </section>
  );
}

type LiveB = ReturnType<typeof useLive>["brokers"];
type LiveA = ReturnType<typeof useLive>["apps"];
const KINDS: [string, string][] = [["heartbeat", "Heartbeat"], ["alerts", "Resource alerts"], ["reports", "Reports"]];

/** On/off for each kind of email: everything, per broker, and per application (heartbeat). */
function Switches({ s, setS, off, setOff, appsOff, setAppsOff, openBroker, setOpenBroker, brokers, apps, oldNotifier }: {
  s: Record<string, string>; setS: (v: Record<string, string>) => void; off: Record<string, string[]>; setOff: (v: Record<string, string[]>) => void;
  appsOff: string[]; setAppsOff: (v: string[]) => void; openBroker: string | null; setOpenBroker: (v: string | null) => void;
  brokers: LiveB; apps: LiveA; oldNotifier: string }) {
  const main: [string, string, string, React.ReactNode][] = [
    ["hb", "Heartbeat emails", "MISSING when an application stops sending its heartbeat, RESTORED when it is back", <HeartPulse key="h" className="h-5 w-5" />],
    ["alerts", "Resource alerts", "CPU, memory, page file, cache or a drive above the threshold, and back to normal", <AlertTriangle key="a" className="h-5 w-5" />],
    ["reports", "Server Health reports", "At the report times below, one per broker and one for administrators", <FileText key="r" className="h-5 w-5" />],
  ];
  const kindOn = (code: string, k: string) => !(off[code] || []).includes(k);
  const flip = (code: string, k: string) => {
    const cur = off[code] || [];
    setOff({ ...off, [code]: cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k] });
  };
  const masterKey: Record<string, string> = { heartbeat: "hb", alerts: "alerts", reports: "reports" };
  return (
    <div className="mb-6" data-testid="switches">
      <h3 className="mb-2 text-[14px] font-bold text-pm-text">Email switches</h3>
      <div className="mb-3 grid grid-cols-1 gap-3 md:grid-cols-3">
        {main.map(([k, label, hint, icon]) => {
          const on = s[k] === "true";
          return (
            <button key={k} type="button" onClick={() => setS({ ...s, [k]: String(!on) })} aria-pressed={on} data-testid={`switch-${k}`}
              className={`flex items-start gap-3 rounded-xl border p-3 text-left transition ${on ? "border-pm-accent bg-pm-accentbg" : "border-pm-border bg-pm-surface2"}`}>
              <span className={on ? "text-pm-accent" : "text-pm-muted"}>{icon}</span>
              <span className="min-w-0 flex-1"><span className="block text-[13.5px] font-bold text-pm-text">{label}</span>
                <span className="block text-[11.5px] text-pm-muted">{hint}</span></span>
              <span className={`relative mt-0.5 h-5 w-9 shrink-0 rounded-full ${on ? "bg-pm-accent" : "bg-pm-border"}`}>
                <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} /></span>
            </button>
          );
        })}
      </div>
      {s.hb === "true" && oldNotifier === "active" && (
        <div className="mb-3 rounded-xl bg-amber-500/10 px-4 py-3 text-[13px] text-amber-700 dark:text-amber-400" data-testid="old-notifier">
          <b>The separate heartbeat-notifier service is still running on the server</b>, so heartbeat emails would arrive twice.
          Stop it once, in the server terminal: <code className="rounded bg-black/10 px-1.5 py-0.5 font-mono text-[12px]">sudo systemctl disable --now heartbeat-notifier</code>
        </div>
      )}
      {s.hb === "true" && (
        <div className="mb-3 flex flex-wrap items-center gap-3 text-[13px] text-pm-text"><span>Send MISSING when an application has been down for</span>
          <Stepper label="seconds" unit="seconds" value={Number(s.grace)} min={10} max={3600} step={10} presets={[30, 60, 120]} onChange={(v) => setS({ ...s, grace: String(v) })} /></div>
      )}
      <div className="overflow-x-auto rounded-xl border border-pm-border">
        <table className="w-full min-w-[560px] text-[13px]" data-testid="switch-table">
          <thead><tr className="bg-pm-surface2 text-left text-[12px] text-pm-muted"><th className="px-3 py-2 font-bold">Broker</th>
            {KINDS.map(([k, l]) => <th key={k} className="px-3 py-2 text-center font-bold">{l}</th>)}</tr></thead>
          <tbody>{brokers.map((b) => {
            const code = b.code.toUpperCase(); const mine = apps.filter((a) => a.broker_id === b.id);
            const offCount = mine.filter((a) => appsOff.includes(String(a.id))).length;
            return (
              <FragmentRow key={b.id}>
                <tr className="border-t border-pm-border">
                  <td className="px-3 py-2">
                    <button type="button" className="flex items-center gap-1.5 font-semibold text-pm-text hover:text-pm-accent" onClick={() => setOpenBroker(openBroker === code ? null : code)} aria-expanded={openBroker === code}>
                      {openBroker === code ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}{b.name}</button>
                    {offCount > 0 && <div className="pl-6 text-[11.5px] text-pm-muted">{offCount} application{offCount > 1 ? "s" : ""} without heartbeat emails</div>}
                  </td>
                  {KINDS.map(([k]) => {
                    const master = s[masterKey[k]] === "true"; const on = kindOn(code, k);
                    return (
                      <td key={k} className="px-3 py-2 text-center">
                        <button type="button" onClick={() => flip(code, k)} aria-pressed={on} aria-label={`${k} for ${b.name}`} data-testid={`sw-${code}-${k}`}
                          className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12px] font-bold ${!master ? "bg-pm-surface2 text-pm-muted opacity-60" : on ? "bg-pm-okbg text-pm-ok" : "bg-pm-surface2 text-pm-muted"}`}
                          title={!master ? "Switched off for everyone above" : undefined}>
                          <Power className="h-3.5 w-3.5" />{on ? "On" : "Off"}</button>
                      </td>
                    );
                  })}
                </tr>
                {openBroker === code && (
                  <tr className="bg-pm-surface2/50"><td colSpan={4} className="px-3 pb-3 pt-1">
                    <div className="mb-1.5 pl-6 text-[12px] font-semibold text-pm-muted">Heartbeat emails per application</div>
                    {!mine.length ? <div className="pl-6 text-[12.5px] text-pm-muted">No applications.</div> : (
                      <div className="flex flex-wrap gap-2 pl-6">{mine.map((a) => {
                        const on = !appsOff.includes(String(a.id));
                        return (
                          <button key={a.id} type="button" aria-pressed={on} data-testid={`app-sw-${a.id}`}
                            onClick={() => setAppsOff(on ? [...appsOff, String(a.id)] : appsOff.filter((x) => x !== String(a.id)))}
                            className={`rounded-lg px-2.5 py-1 text-[12px] font-semibold ${on ? "bg-pm-okbg text-pm-ok" : "bg-pm-surface2 text-pm-muted line-through"}`}>{a.name}</button>
                        );
                      })}</div>
                    )}
                  </td></tr>
                )}
              </FragmentRow>
            );
          })}</tbody>
        </table>
      </div>
      <p className="mt-2 text-[11.5px] text-pm-muted">Off for a broker = no email of that kind about that broker (to its contacts or to administrators); it is still recorded in History as “Switched off”. Click a broker to switch heartbeat emails off for single applications. Press Save to apply.</p>
    </div>
  );
}

function FragmentRow({ children }: { children: React.ReactNode }) { return <>{children}</>; }

interface Rule { name: string; kinds: string[]; brokers: string[]; to: string[]; cc: string[] }
const KIND_LABEL: Record<string, string> = { heartbeat: "Heartbeat", alerts: "Resource alerts", reports: "Reports" };
const EMAIL_RX = /^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$/;

/** Email alerts: each one says what it is for (heartbeat / resource alerts / reports, which brokers) and who gets it in To and CC. */
function EmailAlerts({ list, brokers, onSaved }: { list: Rule[]; brokers: LiveB; onSaved: () => void }) {
  const { busy, run } = useAction();
  const [edit, setEdit] = useState<{ index: number | null; r: Rule } | null>(null);
  const name = (code: string) => brokers.find((b) => b.code.toUpperCase() === code)?.name ?? code;
  async function store(next: Rule[], msg: string) {
    if (await run(() => api.put("/settings/notify.rules", { value: next }), msg)) { setEdit(null); onSaved(); }
  }
  const blank = (): Rule => ({ name: "", kinds: ["heartbeat", "alerts", "reports"], brokers: [], to: [], cc: [] });
  return (
    <div className="mb-6" data-testid="email-alerts">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[14px] font-bold text-pm-text">Email alerts <span className="font-normal text-pm-muted">({list.length})</span></h3>
          <p className="text-[12px] text-pm-muted">Create one alert per audience — e.g. “Modern Algos Admin” for all brokers, and one per broker — with its To and CC addresses.</p>
        </div>
        <button type="button" className={`${pmBtn} h-9 bg-pm-accent text-white`} onClick={() => setEdit({ index: null, r: blank() })} data-testid="add-alert"><MailPlus className="h-4 w-4" />Create email alert</button>
      </div>
      {!list.length ? <p className="rounded-xl border border-dashed border-pm-border p-5 text-center text-[13px] text-pm-muted">No email alerts yet. Create one for Modern Algos and one for each broker.</p> : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {list.map((r, i) => (
            <div key={r.name} className="rounded-2xl border border-pm-border bg-pm-surface2/60 p-4" data-testid={`alert-rule-${r.name}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate text-[15px] font-bold text-pm-text">{r.name}</div>
                  <div className="text-[12px] text-pm-muted">{r.brokers.includes("*") ? "All brokers" : r.brokers.map(name).join(", ")}</div>
                </div>
                <div className="flex shrink-0">
                  <button type="button" title="Send a test email" aria-label={`Send a test email for ${r.name}`} className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface hover:text-pm-accent" disabled={busy}
                    onClick={() => void run(() => api.post("/notify/test", { rule: r.name }), `Test email for ${r.name} — see History`)}><Send className="h-4 w-4" /></button>
                  <button type="button" title="Edit" aria-label={`Edit ${r.name}`} className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface hover:text-pm-accent" onClick={() => setEdit({ index: i, r: { ...r } })}><Pencil className="h-4 w-4" /></button>
                  <button type="button" title="Delete" aria-label={`Delete ${r.name}`} className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-badbg hover:text-pm-bad" disabled={busy}
                    onClick={() => void store(list.filter((_, j) => j !== i), `${r.name} deleted`)}><Trash2 className="h-4 w-4" /></button>
                </div>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">{r.kinds.map((k) => <span key={k} className="rounded-md bg-pm-accentbg px-2 py-0.5 text-[11.5px] font-bold text-pm-accent">{KIND_LABEL[k] ?? k}</span>)}</div>
              <dl className="mt-3 space-y-1 text-[12.5px]">
                <div className="flex gap-2"><dt className="w-7 shrink-0 font-bold text-pm-muted">To</dt><dd className="min-w-0 break-words text-pm-text">{r.to.join(", ")}</dd></div>
                <div className="flex gap-2"><dt className="w-7 shrink-0 font-bold text-pm-muted">CC</dt><dd className="min-w-0 break-words text-pm-text">{r.cc.length ? r.cc.join(", ") : <span className="text-pm-muted">—</span>}</dd></div>
              </dl>
            </div>
          ))}
        </div>
      )}
      <p className="mt-2 text-[11.5px] text-pm-muted">An alert for all brokers gets every heartbeat email and resource alert, and the combined report; a broker's alert gets that broker's emails and its own report. Changes here are saved at once.</p>
      {edit && <RuleForm initial={edit.r} isNew={edit.index === null} taken={list.filter((_, j) => j !== edit.index).map((x) => x.name.toLowerCase())} brokers={brokers} busy={busy} onCancel={() => setEdit(null)}
        onSave={(r) => void store(edit.index === null ? [...list, r] : list.map((x, j) => (j === edit.index ? r : x)), edit.index === null ? `${r.name} created` : `${r.name} saved`)} />}
    </div>
  );
}

function RuleForm({ initial, isNew, taken, brokers, busy, onCancel, onSave }: { initial: Rule; isNew: boolean; taken: string[]; brokers: LiveB; busy: boolean; onCancel: () => void; onSave: (r: Rule) => void }) {
  const [r, setR] = useState<Rule>(initial);
  const [toL, setTo] = useState<string[]>(initial.to);
  const [ccL, setCc] = useState<string[]>(initial.cc);
  const all = r.brokers.includes("*");
  const bad = [...toL, ...ccL].filter((e) => !EMAIL_RX.test(e));
  const nameTaken = taken.includes(r.name.trim().toLowerCase());
  const ok = !!r.name.trim() && !nameTaken && toL.length > 0 && !bad.length && r.kinds.length > 0 && r.brokers.length > 0;
  const flipKind = (k: string) => setR({ ...r, kinds: r.kinds.includes(k) ? r.kinds.filter((x) => x !== k) : [...r.kinds, k] });
  const flipBroker = (c: string) => {
    const next = r.brokers.includes(c) ? r.brokers.filter((x) => x !== c) : [...r.brokers.filter((x) => x !== "*"), c];
    const auto = brokers.find((b) => b.code.toUpperCase() === next[0])?.name;
    setR({ ...r, brokers: next, name: isNew && next.length === 1 && auto && (!r.name || brokers.some((b) => b.name === r.name) || r.name === "Modern Algos Admin") ? auto : r.name });
  };
  const chip = (on: boolean) => `rounded-lg px-3 py-1.5 text-[12.5px] font-semibold ${on ? "bg-pm-accent text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3" onClick={onCancel} role="dialog" aria-modal="true" aria-label="Email alert" data-testid="rule-form">
      <div className="max-h-[92vh] w-full max-w-[600px] space-y-4 overflow-y-auto rounded-2xl bg-pm-surface p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="text-[17px] font-bold text-pm-text">{isNew ? "Create email alert" : `Edit ${initial.name}`}</div>
        <div><div className="mb-1.5 text-[12.5px] font-semibold text-pm-muted">For</div>
          <div className="flex flex-wrap gap-2">
            <button type="button" aria-pressed={all} className={chip(all)} onClick={() => setR({ ...r, brokers: all ? [] : ["*"], name: isNew && (!r.name || brokers.some((b) => b.name === r.name)) ? "Modern Algos Admin" : r.name })} data-testid="broker-all">All brokers</button>
            {brokers.map((b) => { const c = b.code.toUpperCase(); return <button key={b.id} type="button" aria-pressed={!all && r.brokers.includes(c)} className={chip(!all && r.brokers.includes(c))} onClick={() => flipBroker(c)} data-testid={`broker-${c}`}>{b.name}</button>; })}
          </div></div>
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Name</span>
          <input className={pmInput} value={r.name} maxLength={80} onChange={(e) => setR({ ...r, name: e.target.value })} aria-label="Name" data-testid="rule-name" />
          {nameTaken && <span className="mt-1 block text-[12px] text-pm-bad">Another email alert already has this name.</span>}</label>
        <div><div className="mb-1.5 text-[12.5px] font-semibold text-pm-muted">Emails</div>
          <div className="flex flex-wrap gap-2">{Object.entries(KIND_LABEL).map(([k, l]) => <button key={k} type="button" aria-pressed={r.kinds.includes(k)} className={chip(r.kinds.includes(k))} onClick={() => flipKind(k)} data-testid={`kind-${k}`}>{l}</button>)}</div></div>
        <EmailChips label="To" value={toL} onChange={setTo} placeholder="Type an address and press Enter — or paste a list" testid="rule-to" />
        <EmailChips label="CC (optional)" value={ccL} onChange={setCc} placeholder="Add people to copy" testid="rule-cc" />
        {!!bad.length && <div className="-mt-2 text-[12.5px] text-pm-bad">Not a valid email address: {bad.join(", ")}</div>}
        <p className="text-[11.5px] text-pm-muted">Add as many addresses as you need: press Enter, comma or space after each, or paste a whole list (e.g. from Outlook or Gmail). Each address gets one copy, even when it is in several alerts.</p>
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className={`${pmBtn} bg-pm-surface2 text-pm-text`} onClick={onCancel}>Cancel</button>
          <button type="button" className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !ok} onClick={() => onSave({ ...r, name: r.name.trim(), to: toL, cc: ccL.filter((e) => !toL.map((x) => x.toLowerCase()).includes(e.toLowerCase())) })} data-testid="save-rule"><Save className="h-4 w-4" />Save</button>
        </div>
      </div>
    </div>
  );
}
