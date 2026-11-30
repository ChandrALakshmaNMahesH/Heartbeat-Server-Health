import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, CircleSlash, Copy, Link2, Loader2, Save, Server, ServerCog } from "lucide-react";
import { StatTile } from "@/components/premium/StatTile";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useLive } from "@/layouts/PremiumLayout";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";

interface PromServer { id: string; name: string; host_name: string | null; custom_name: string | null; kind: string; up: boolean; broker_code: string | null }
interface OtherTarget { job: string; targets: number; up: number }

/** Server Health Setup (admins): link each Prometheus server to a broker, name it, and see how to add more. */
export default function ServerSetupPage() {
  const { brokers } = useLive();
  const { data, error, reload } = useFetch<{ items: PromServer[]; other_targets: OtherTarget[] }>("/servers", {}, 30_000);
  const [links, setLinks] = useState<Record<string, string>>({});
  const [names, setNames] = useState<Record<string, string>>({});
  const [loaded, setLoaded] = useState(false);
  const { busy, run } = useAction();
  useEffect(() => {
    if (!data || loaded) return;
    const l: Record<string, string> = {}, n: Record<string, string> = {};
    data.items.forEach((h) => { if (h.broker_code) l[h.id] = h.broker_code; if (h.custom_name) n[h.id] = h.custom_name; });
    setLinks(l); setNames(n); setLoaded(true);
  }, [data, loaded]);
  const items = data?.items ?? [];
  const norm = (o: Record<string, string>) => JSON.stringify(Object.entries(o).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v).sort());
  const savedL = Object.fromEntries(items.filter((h) => h.broker_code).map((h) => [h.id, h.broker_code!]));
  const savedN = Object.fromEntries(items.filter((h) => h.custom_name).map((h) => [h.id, h.custom_name!]));
  const dirty = loaded && (norm(links) !== norm(savedL) || norm(names) !== norm(savedN));
  const linked = useMemo(() => items.filter((h) => links[h.id]).length, [items, links]);
  async function save() {
    const clean = Object.fromEntries(Object.entries(names).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v));
    const ok = await run(async () => {
      await api.put("/settings/metrics.server_brokers", { value: links });
      await api.put("/settings/metrics.server_names", { value: clean });
    }, "Saved — servers now show under their broker's Server Health");
    if (ok !== undefined) { setLoaded(false); void reload(); }
  }
  return (
    <div className="mx-auto max-w-[1200px]">
      <div className="mb-6">
        <div className="mb-1 text-[12.5px] text-pm-muted"><Link to="/servers" className="hover:text-pm-accent">Server Health</Link> / Setup</div>
        <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">Server Health <span className="font-medium text-pm-accent">/ Setup</span></h1>
        <p className="mt-1 max-w-3xl text-[13.5px] text-pm-muted">Servers are found automatically in Prometheus (Windows or Linux exporter). Choose the broker each server runs for and, if you like, a display name. Nothing is linked automatically.</p>
      </div>

      {error && !data ? <div className="pm-card p-10 text-center font-semibold text-pm-bad">{error}</div> : !data ? (
        <div className="pm-card flex items-center justify-center gap-2 p-16 text-pm-muted"><Loader2 className="h-5 w-5 animate-spin" />Reading Prometheus…</div>
      ) : (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
            <StatTile icon={<Server />} value={items.length} label="Servers found" />
            <StatTile icon={<CheckCircle2 />} value={items.filter((h) => h.up).length} label="UP" tone="ok" />
            <StatTile icon={<Link2 />} value={linked} label="Linked to a broker" />
            <StatTile icon={<CircleSlash />} value={items.length - linked} label="Not linked" tone={items.length - linked ? "bad" : "unk"} />
          </div>

          <section className="pm-card mb-6 overflow-hidden" data-testid="setup-table">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-pm-border px-4 py-3 sm:px-5">
              <h2 className="text-[17px] font-bold text-pm-text">Servers in Prometheus</h2>
              <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !dirty} onClick={() => void save()} data-testid="setup-save"><Save className="h-4 w-4" />Save changes</button>
            </div>
            {!items.length ? <p className="px-5 py-8 text-center text-[13.5px] text-pm-muted">Prometheus has no server with the Windows or Linux exporter yet — see “Add a new server” below.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] text-[13.5px]">
                  <thead><tr className="bg-pm-surface2 text-left text-[12px] font-bold text-pm-muted">
                    <th className="px-4 py-2.5">Status</th><th className="px-4 py-2.5">Server (EC2 name)</th><th className="px-4 py-2.5">Type</th><th className="px-4 py-2.5">Display name</th><th className="px-4 py-2.5">Broker</th>
                  </tr></thead>
                  <tbody>
                    {items.map((h) => (
                      <tr key={h.id} className="border-t border-pm-border" data-testid={`setup-row-${h.host_name || h.id}`}>
                        <td className="px-4 py-2.5"><span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-extrabold ${h.up ? "bg-pm-okbg text-pm-ok" : "bg-pm-badbg text-pm-bad"}`}><span className={`h-1.5 w-1.5 rounded-full ${h.up ? "bg-pm-ok" : "bg-pm-bad"}`} />{h.up ? "UP" : "DOWN"}</span></td>
                        <td className="px-4 py-2.5 font-mono text-[13px] font-semibold text-pm-text">{h.host_name || "(no host name)"}</td>
                        <td className="px-4 py-2.5 text-pm-muted">{h.kind === "windows" ? "Windows" : "Linux"}</td>
                        <td className="px-4 py-2.5"><input className={`${pmInput} w-full min-w-[180px]`} placeholder="Optional, e.g. Trading Server 1" value={names[h.id] ?? ""} aria-label={`Display name for ${h.host_name || h.id}`}
                          onChange={(e) => setNames((m) => ({ ...m, [h.id]: e.target.value }))} /></td>
                        <td className="px-4 py-2.5"><select className={`${pmInput} w-full min-w-[170px] ${links[h.id] ? "" : "text-pm-muted"}`} value={links[h.id] || ""} aria-label={`Broker for ${h.host_name || h.id}`}
                          onChange={(e) => setLinks((m) => { const n = { ...m }; if (e.target.value) n[h.id] = e.target.value; else delete n[h.id]; return n; })}>
                          <option value="">— not linked —</option>
                          {brokers.map((b) => <option key={b.id} value={b.code}>{b.name}</option>)}
                        </select></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {dirty && <div className="border-t border-pm-border bg-pm-surface2 px-5 py-2.5 text-[12.5px] text-pm-muted">You have unsaved changes.</div>}
          </section>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.5fr,1fr]">
            <section className="pm-card p-5 sm:p-6">
              <h2 className="mb-1 flex items-center gap-2 text-[17px] font-bold text-pm-text"><ServerCog className="h-5 w-5 text-pm-accent" />Add a new server</h2>
              <p className="mb-4 text-[13px] text-pm-muted">The platform only reads Prometheus — it never changes it. A new server appears in the table above by itself, within a minute of Prometheus scraping it.</p>
              <ol className="space-y-3 text-[13.5px] text-pm-text">
                <li><b>1. Install the exporter on the server.</b> Windows: <a className="font-semibold text-pm-accent" href="https://github.com/prometheus-community/windows_exporter/releases" target="_blank" rel="noreferrer">windows_exporter</a> (listens on port 9182). Linux: <a className="font-semibold text-pm-accent" href="https://github.com/prometheus/node_exporter/releases" target="_blank" rel="noreferrer">node_exporter</a> (port 9100).</li>
                <li><b>2. Allow the monitoring server to reach that port</b> (security group: inbound 9182 or 9100 from the monitoring server only).</li>
                <li><b>3. Add the server to Prometheus</b> — whoever manages Prometheus adds its private IP to the existing job in <code className="rounded bg-pm-surface2 px-1.5 font-mono text-[12px]">prometheus.yml</code> and reloads Prometheus:
                  <CodeLine text={'- targets: ["<private-ip>:9182"]'} /></li>
                <li><b>4. Come back here</b>, choose its broker and save.</li>
              </ol>
            </section>
            <section className="pm-card p-5 sm:p-6">
              <h2 className="mb-1 text-[17px] font-bold text-pm-text">Other Prometheus targets</h2>
              <p className="mb-3 text-[13px] text-pm-muted">Things Prometheus scrapes that are not servers with a Windows/Linux exporter (for example Prometheus itself). They cannot be shown in Server Health.</p>
              {!data.other_targets.length ? <p className="text-[13px] text-pm-muted">None.</p> : (
                <ul className="divide-y divide-pm-border rounded-xl border border-pm-border text-[13px]" data-testid="other-targets">
                  {data.other_targets.map((t) => (
                    <li key={t.job} className="flex items-center justify-between gap-3 px-3 py-2"><span className="font-mono font-semibold text-pm-text">job: {t.job}</span>
                      <span className="text-pm-muted">{t.targets} target{t.targets === 1 ? "" : "s"} · <span className={t.up === t.targets ? "text-pm-ok" : "text-pm-bad"}>{t.up} up</span></span></li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

function CodeLine({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <span className="mt-2 flex items-center gap-2 rounded-lg bg-pm-surface2 px-3 py-2 font-mono text-[12.5px]">
      <span className="flex-1 overflow-x-auto whitespace-pre">{text}</span>
      <button type="button" className="text-pm-muted hover:text-pm-accent" aria-label="Copy" onClick={() => { navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }).catch(() => undefined); }}>
        {done ? <CheckCircle2 className="h-4 w-4 text-pm-ok" /> : <Copy className="h-4 w-4" />}
      </button>
    </span>
  );
}
