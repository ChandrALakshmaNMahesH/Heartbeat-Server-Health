import { useState } from "react";
import { History, Plus, Save, X } from "lucide-react";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtStamp } from "@/live/time";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";

interface Cell { version: string | null; since?: string; last_seen?: string; source?: string; vs_reference?: "same" | "behind" | "ahead"; runs?: boolean }
interface Matrix { reference: string | null; columns: { code: string; name: string; reference: boolean }[]; rows: { application: string; cells: Record<string, Cell | null> }[] }
interface Hist { broker_code: string; application: string; items: { version: string; source: string; from: string; last_seen: string; recorded_by: string | null; note: string | null; sample: string | null }[] }

const VS = { same: ["Same", "bg-pm-okbg text-pm-ok"], behind: ["Behind", "bg-pm-badbg text-pm-bad"], ahead: ["Ahead", "bg-amber-500/15 text-amber-800 dark:text-amber-400"] } as const;

/** ModernAlgos production versions and each client's versions side by side. */
export default function VersionsPage() {
  const { tz } = useLive();
  const { can } = useAuth();
  const { data, error, reload } = useFetch<Matrix>("/versions", {}, 60_000);
  const [hist, setHist] = useState<{ broker: string; app: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const behind = data ? data.rows.reduce((n, r) => n + Object.values(r.cells).filter((c) => c?.vs_reference === "behind").length, 0) : 0;
  return (
    <div className="mx-auto max-w-[1400px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[24px] font-extrabold tracking-tight text-pm-text sm:text-[26px]">Application <span className="font-medium text-pm-accent">Versions</span></h1>
          <p className="mt-1 text-[13.5px] text-pm-muted">ModernAlgos production versions and each client's versions side by side. Read from the application logs; versions can also be recorded by hand.</p>
        </div>
        {can("settings.manage") && <button className={`${pmBtn} bg-pm-accent text-white`} onClick={() => setAdding(true)} data-testid="add-version"><Plus className="h-4 w-4" />Record a version</button>}
      </div>
      {data && behind > 0 && <div className="mb-4 rounded-xl bg-pm-badbg px-4 py-2.5 text-[13.5px] font-semibold text-pm-bad" data-testid="behind-note">{behind} client installation{behind > 1 ? "s are" : " is"} behind the ModernAlgos production version.</div>}
      <section className="pm-card overflow-hidden" data-testid="versions">
        {error ? <p className="p-6 text-pm-bad">{error}</p> : !data ? <p className="p-6 text-pm-muted">Loading…</p> : !data.rows.length ? (
          <p className="p-10 text-center text-[13.5px] text-pm-muted">No versions yet. They appear when applications log a line such as “Exe Started. Version 2.4.1”, or when one is recorded by hand.</p>
        ) : (
          <div className="overflow-x-auto"><table className="w-full min-w-[720px] border-collapse text-[13px]">
            <thead><tr className="bg-pm-surface2 text-left">
              <th className="sticky left-0 z-10 bg-pm-surface2 px-4 py-3 text-[12px] font-bold text-pm-muted">Application</th>
              {data.columns.map((c) => (
                <th key={c.code} className={`px-4 py-3 text-[12px] font-bold ${c.reference ? "bg-pm-accentbg text-pm-accent" : "text-pm-muted"}`}>{c.name}{c.reference && <div className="text-[10.5px] font-semibold uppercase tracking-wide">Production reference</div>}</th>
              ))}
            </tr></thead>
            <tbody>{data.rows.map((r) => (
              <tr key={r.application} className="border-t border-pm-border" data-testid={`ver-${r.application}`}>
                <td className="sticky left-0 z-10 bg-pm-surface px-4 py-3 font-semibold text-pm-text">{r.application}</td>
                {data.columns.map((c) => {
                  const cell = r.cells[c.code];
                  return (
                    <td key={c.code} className={`px-4 py-3 align-top ${c.reference ? "bg-pm-accentbg/40" : ""}`}>
                      {!cell ? <span className="text-pm-muted">—</span> : !cell.version ? <span className="text-[12px] text-pm-muted">runs · version not reported</span> : (
                        <button className="text-left" onClick={() => setHist({ broker: c.code, app: r.application })} title="Version history">
                          <span className="font-mono text-[14px] font-bold text-pm-text">{cell.version}</span>
                          {cell.vs_reference && <span className={`ml-2 rounded-md px-1.5 py-0.5 text-[10.5px] font-bold ${VS[cell.vs_reference][1]}`}>{VS[cell.vs_reference][0]}</span>}
                          <div className="text-[11.5px] text-pm-muted">since {fmtStamp(cell.since, tz).replace(/, \d\d:\d\d:\d\d.*/, "")}{cell.source === "MANUAL" ? " · by hand" : ""}</div>
                        </button>
                      )}
                    </td>
                  );
                })}
              </tr>))}</tbody>
          </table></div>
        )}
      </section>
      <p className="mt-3 text-[12px] text-pm-muted">Click a version to see its history. “Behind” means older than the ModernAlgos production version.</p>
      {hist && <HistoryPanel {...hist} onClose={() => setHist(null)} />}
      {adding && data && <AddVersion columns={data.columns} apps={data.rows.map((r) => r.application)} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); void reload(); }} />}
    </div>
  );
}

function HistoryPanel({ broker, app, onClose }: { broker: string; app: string; onClose: () => void }) {
  const { tz } = useLive();
  const { data } = useFetch<Hist>("/versions/history", { broker, application: app });
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3" onClick={onClose} role="dialog" aria-modal="true" data-testid="history-panel">
      <div className="w-full max-w-[640px] rounded-2xl bg-pm-surface p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between"><div><div className="flex items-center gap-2 text-[17px] font-bold text-pm-text"><History className="h-5 w-5 text-pm-accent" />{app}</div><div className="text-[13px] text-pm-muted">{broker} · version history</div></div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface2"><X className="h-5 w-5" /></button></div>
        <ol className="space-y-3">{(data?.items ?? []).map((h, i) => (
          <li key={i} className="rounded-xl border border-pm-border p-3">
            <div className="flex flex-wrap items-baseline gap-2"><span className="font-mono text-[15px] font-bold text-pm-text">{h.version}</span>{i === 0 && <span className="rounded-md bg-pm-okbg px-1.5 text-[11px] font-bold text-pm-ok">current</span>}
              <span className="text-[12px] text-pm-muted">{fmtStamp(h.from, tz)} → {i === 0 ? "now" : fmtStamp(h.last_seen, tz)} · {h.source === "MANUAL" ? `recorded by ${h.recorded_by}` : "from logs"}</span></div>
            {h.note && <div className="mt-1 text-[12.5px] text-pm-text">{h.note}</div>}
            {h.sample && <div className="mt-1 truncate font-mono text-[11.5px] text-pm-muted" title={h.sample}>{h.sample}</div>}
          </li>))}</ol>
      </div>
    </div>
  );
}

function AddVersion({ columns, apps, onClose, onSaved }: { columns: Matrix["columns"]; apps: string[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ broker_code: columns[0]?.code ?? "", application: "", version: "", note: "" });
  const { busy, run } = useAction();
  const okV = /^\s*[vV]?\d+(\.\d+){0,3}([-+ ._]?[A-Za-z0-9]+)*\s*$/.test(f.version);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3" onClick={onClose} role="dialog" aria-modal="true">
      <div className="w-full max-w-[520px] space-y-3 rounded-2xl bg-pm-surface p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="text-[17px] font-bold text-pm-text">Record a version</div>
        <select className={pmInput} value={f.broker_code} onChange={(e) => setF({ ...f, broker_code: e.target.value })} aria-label="Broker">{columns.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}</select>
        <input className={pmInput} list="ver-apps" placeholder="Application, e.g. AT_Trades" value={f.application} onChange={(e) => setF({ ...f, application: e.target.value })} aria-label="Application" />
        <datalist id="ver-apps">{apps.map((a) => <option key={a} value={a} />)}</datalist>
        <input className={pmInput} placeholder="Version, e.g. 2.5.0" value={f.version} onChange={(e) => setF({ ...f, version: e.target.value })} aria-label="Version" />
        {f.version.trim() && !okV && <div className="-mt-1 text-[12.5px] text-pm-bad" data-testid="version-hint">A version starts with a number, e.g. 2.5.0, v2.5 or 2.5.0-beta1.</div>}
        <input className={pmInput} placeholder="Note (optional), e.g. deployed by release team" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} aria-label="Note" />
        <div className="flex justify-end gap-2 pt-1">
          <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} onClick={onClose}>Cancel</button>
          <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !f.application.trim() || !okV}
            onClick={async () => { if (await run(() => api.post("/versions", f), "Version recorded")) onSaved(); }}><Save className="h-4 w-4" />Save</button>
        </div>
      </div>
    </div>
  );
}
