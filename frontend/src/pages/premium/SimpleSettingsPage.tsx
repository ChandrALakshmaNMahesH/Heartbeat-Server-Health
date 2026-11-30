import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Save } from "lucide-react";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { pmBtn, pmInput } from "@/pages/premium/UsersAccessPage";
import { Stepper } from "@/components/premium/Controls";
import { ChevronDown } from "lucide-react";

const TIMINGS: { key: string; label: string; hint: string; min: number; max: number }[] = [
  { key: "heartbeat.expected_interval_seconds", label: "Expected heartbeat every (seconds)", hint: "Shown on every card", min: 1, max: 3600 },
  { key: "heartbeat.default_timeout_seconds", label: "Mark DOWN after (seconds without a heartbeat)", hint: "Default 30", min: 10, max: 86400 },
  { key: "heartbeat.default_poll_interval_seconds", label: "Check every (seconds)", hint: "Default 10", min: 5, max: 3600 },
];
const LOOKBACK = { minutes: "discovery.lookback_minutes", hours: "heartbeat.initial_lookback_hours" };

export default function SimpleSettingsPage() {
  const { can } = useAuth();
  const admin = can("settings.manage");
  return (
    <div className="mx-auto max-w-[900px] space-y-6">
      <div>
        <h1 className="text-[26px] font-extrabold tracking-tight text-pm-text">{admin ? "Settings" : "My Account"}</h1>
        <p className="mt-1 text-[14px] text-pm-muted">{admin
          ? "Brokers and applications are detected automatically. Here you only set the timings, broker display names and your password."
          : "Change your password."}</p>
      </div>
      {admin && <Timings />}
      {admin && <BrokerNames />}
      {admin && <Detection />}
      {admin && (
        <Section id="servers" title="Servers (Server Health)">
          <p className="-mt-2 text-[13.5px] text-pm-muted">Linking servers to brokers and naming them now has its own page.</p>
          <Link to="/servers/setup" className="mt-3 inline-block font-semibold text-pm-accent">Open Server Health Setup →</Link>
        </Section>
      )}
      <Password />
    </div>
  );
}

function Section({ title, children, id }: { title: string; children: React.ReactNode; id?: string }) {
  return <section id={id} className="pm-card scroll-mt-4 p-5 sm:p-6"><h2 className="mb-4 text-[17px] font-bold text-pm-text">{title}</h2>{children}</section>;
}

function Timings() {
  const { data, reload } = useFetch<{ settings: { key: string; value: unknown }[] }>("/settings");
  const [vals, setVals] = useState<Record<string, string>>({});
  const { busy, run } = useAction();
  useEffect(() => {
    if (!data) return;
    const m: Record<string, string> = {};
    for (const t of TIMINGS) m[t.key] = String(data.settings.find((s) => s.key === t.key)?.value ?? "");
    const mins = Number(data.settings.find((s) => s.key === LOOKBACK.minutes)?.value ?? 10080);
    m.lookback = String(Math.max(1, Math.round(mins / 1440)));
    setVals(m);
  }, [data]);
  async function save() {
    const ok = await run(async () => {
      for (const t of TIMINGS) {
        const cur = data?.settings.find((s) => s.key === t.key)?.value;
        if (String(cur) !== vals[t.key]) await api.put(`/settings/${t.key}`, { value: Number(vals[t.key]) });
      }
      const days = Number(vals.lookback);
      const curMins = Number(data?.settings.find((s) => s.key === LOOKBACK.minutes)?.value);
      if (days * 1440 !== curMins) {
        await api.put(`/settings/${LOOKBACK.minutes}`, { value: days * 1440 });
        await api.put(`/settings/${LOOKBACK.hours}`, { value: days * 24 });
      }
      return true;
    }, "Timings saved — applied within seconds");
    if (ok !== undefined) void reload();
  }
  const lb = Number(vals.lookback);
  const bad = TIMINGS.some((t) => { const n = Number(vals[t.key]); return !Number.isInteger(n) || n < t.min || n > t.max; })
    || !Number.isInteger(lb) || lb < 1 || lb > 90;
  return (
    <Section title="Heartbeat timings and past data (all brokers)">
      <div className="grid gap-5 sm:grid-cols-3">
        {TIMINGS.map((t) => (
          <div key={t.key}>
            <span className="ctl-field-label">{t.label}</span>
            <Stepper label={t.label} unit="s" value={Number(vals[t.key])} min={t.min} max={t.max} step={t.min >= 10 ? 5 : 1}
              presets={t.key.includes("timeout") ? [30, 60] : t.key.includes("poll") ? [10, 30] : [30, 60]} onChange={(v) => setVals({ ...vals, [t.key]: String(v) })} />
            <span className="ctl-field-hint">{t.hint}</span>
          </div>
        ))}
        <div className="sm:col-span-3">
          <span className="ctl-field-label">Read past logs for detection</span>
          <Stepper label="days" unit={Number(vals.lookback) === 1 ? "day" : "days"} value={Number(vals.lookback)} min={1} max={90} presets={[1, 7, 30]} onChange={(v) => setVals({ ...vals, lookback: String(v) })} />
          <span className="ctl-field-hint">How far back the existing Elasticsearch logs are read to find brokers and applications, and each application's last heartbeat. Default 7. (Each application's own history page can show up to 90 days regardless.)</span>
        </div>
      </div>
      <div className="mt-4 flex justify-end">
        <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || bad || !data} onClick={() => void save()}><Save className="h-4 w-4" />Save timings</button>
      </div>
    </Section>
  );
}

function BrokerNames() {
  const { brokers } = useLive();
  const [names, setNames] = useState<Record<number, string>>({});
  const { busy, run } = useAction();
  useEffect(() => { setNames((n) => { const m = { ...n }; brokers.forEach((b) => { if (m[b.id] === undefined) m[b.id] = b.name; }); return m; }); }, [brokers]);
  async function rename(id: number) {
    await run(async () => {
      const { data: full } = await api.get(`/brokers/${id}`);
      const keep = ["code", "description", "environment", "default_index_pattern", "default_heartbeat_message",
        "poll_interval_seconds", "timeout_seconds", "timezone", "schedule_id", "enabled"];
      const body: Record<string, unknown> = {};
      keep.forEach((k) => { if (k in full) body[k] = full[k]; });
      body.name = names[id].trim();
      await api.put(`/brokers/${id}`, body);
    }, "Broker renamed");
  }
  return (
    <Section title="Broker display names">
      <p className="-mt-2 mb-4 text-[13px] text-pm-muted">Brokers are created automatically from the index names (kedia-* → KEDIA). Give them a friendly name here; the code stays the same.</p>
      <div className="space-y-2.5">
        {brokers.map((b) => (
          <div key={b.id} className="flex flex-wrap items-center gap-3">
            <span className="w-36 shrink-0 font-mono text-[12.5px] text-pm-muted">{b.code}</span>
            <input className={`${pmInput} max-w-xs flex-1`} value={names[b.id] ?? b.name} onChange={(e) => setNames({ ...names, [b.id]: e.target.value })} aria-label={`Display name for ${b.code}`} />
            <button className={`${pmBtn} bg-pm-surface2 text-pm-text hover:text-pm-accent`} disabled={busy || !(names[b.id] || "").trim() || names[b.id] === b.name}
              onClick={() => void rename(b.id)}>Save</button>
          </div>
        ))}
        {!brokers.length && <p className="text-[13px] text-pm-muted">No brokers detected yet.</p>}
      </div>
    </Section>
  );
}

function Password() {
  const { logout } = useAuth();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const { busy, run } = useAction();
  const ok = next.length >= 10 && /[A-Za-z]/.test(next) && /\d/.test(next);
  return (
    <Section title="Change my password">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Current password</span>
          <input className={pmInput} type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></label>
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">New password</span>
          <input className={pmInput} type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          <span className="mt-1 block text-[12px] text-pm-muted">At least 10 characters with letters and digits.</span></label>
      </div>
      <div className="mt-4 flex justify-end">
        <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !cur || !ok} onClick={async () => {
          if (await run(() => api.post("/auth/change-password", { current_password: cur, new_password: next }), "Password changed — please sign in again")) void logout();
        }}>Change password</button>
      </div>
    </Section>
  );
}

interface Found { broker: string; name: string; found: string[]; count: number; sample: string | null }

/** How client codes and versions are recognised in the logs, with a Test on real recent logs. */
function Detection() {
  const { data, reload } = useFetch<{ settings: { key: string; value: unknown }[] }>("/settings");
  const { brokers } = useLive();
  const keys = ["clients.keyword", "clients.pattern", "versions.keyword", "versions.pattern", "versions.reference_broker"];
  const [v, setV] = useState<Record<string, string>>({});
  const [res, setRes] = useState<{ kind: string; items: Found[] } | null>(null);
  const { busy, run } = useAction();
  useEffect(() => { if (data) setV(Object.fromEntries(keys.map((k) => [k, String(data.settings.find((s) => s.key === k)?.value ?? "")]))); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  async function test(kind: "clients" | "versions") {
    const r = await run(() => api.post<{ items: Found[] }>("/log-patterns/test", { kind, pattern: v[`${kind}.pattern`], keyword: v[`${kind}.keyword`], hours: kind === "versions" ? 168 : 24 }));
    if (r) setRes({ kind, items: r.data.items });
  }
  async function save() {
    if (await run(async () => { for (const k of keys) await api.put(`/settings/${k}`, { value: v[k] }); return true; }, "Detection rules saved")) void reload();
  }
  const field = (k: string, label: string, mono = true) => (
    <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">{label}</span>
      <input className={`${pmInput} ${mono ? "font-mono text-[13px]" : ""}`} value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} aria-label={label} /></label>
  );
  return (
    <Section id="detection" title="Client codes & versions in the logs">
      <p className="-mt-2 mb-4 text-[13px] text-pm-muted">Tell the platform what your client codes and versions look like — pick it below, no codes to write. Press Test to see what it finds in each broker's logs (client codes: last 24 hours; versions: last 7 days, since versions are logged when an application starts) before saving.</p>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-pm-border p-4">
          <div className="font-bold text-pm-text">Client codes</div>
          {field("clients.keyword", "Word that is on every client line")}
          <ClientCodeShape pattern={v["clients.pattern"] ?? ""} onChange={(x) => setV({ ...v, "clients.pattern": x })} />
          <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} disabled={busy} onClick={() => void test("clients")} data-testid="test-clients">Test</button>
        </div>
        <div className="space-y-3 rounded-xl border border-pm-border p-4">
          <div className="font-bold text-pm-text">Versions</div>
          {field("versions.keyword", "Word that is on version lines")}
          <VersionShape pattern={v["versions.pattern"] ?? ""} onChange={(x) => setV({ ...v, "versions.pattern": x })} />
          <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Production reference</span>
            <select className={pmInput} value={v["versions.reference_broker"] ?? ""} onChange={(e) => setV({ ...v, "versions.reference_broker": e.target.value })} aria-label="Production reference">
              {brokers.map((b) => <option key={b.id} value={b.code}>{b.name}</option>)}</select></label>
          <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} disabled={busy} onClick={() => void test("versions")} data-testid="test-versions">Test</button>
        </div>
      </div>
      {res && (
        <div className="mt-4 rounded-xl border border-pm-border p-4" data-testid="test-result">
          <div className="mb-2 font-bold text-pm-text">Found in the last {res.kind === "clients" ? "24 hours" : "7 days"} ({res.kind === "clients" ? "client codes" : "application versions"})</div>
          <ul className="space-y-2 text-[13px]">{res.items.map((r) => (
            <li key={r.broker}><span className="font-semibold text-pm-text">{r.name}</span>: {r.count ? <span className="font-mono text-pm-accent">{r.found.slice(0, 12).join(", ")}{r.count > 12 ? ` … (${r.count})` : ""}</span> : <span className="text-pm-muted">nothing</span>}
              {r.sample && <div className="truncate font-mono text-[11.5px] text-pm-muted" title={r.sample}>e.g. {r.sample}</div>}</li>))}</ul>
        </div>
      )}
      <div className="mt-4 flex justify-end"><button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy} onClick={() => void save()}><Save className="h-4 w-4" />Save rules</button></div>
    </Section>
  );
}


const CODE_RX = /^\\b\[A-Z\]\{(\d+)(?:,(\d+))?\}\\d\{(\d+)(?:,(\d+))?\}\\b$/;
const buildCode = (l1: number, l2: number, d1: number, d2: number) =>
  `\\b[A-Z]{${l1},${l2}}\\d{${d1},${d2}}\\b`;

/** What a client code looks like, chosen with steppers or learnt from examples; the pattern is written for you. */
function ClientCodeShape({ pattern, onChange }: { pattern: string; onChange: (p: string) => void }) {
  const m = pattern.match(CODE_RX);
  const [l1, l2, d1, d2] = m ? [Number(m[1]), Number(m[2] ?? m[1]), Number(m[3]), Number(m[4] ?? m[3])] : [1, 2, 5, 8];
  const [ex, setEx] = useState("");
  const [adv, setAdv] = useState(!m && !!pattern);
  const set = (a: number, b: number, c: number, d: number) => onChange(buildCode(Math.min(a, b), Math.max(a, b), Math.min(c, d), Math.max(c, d)));
  const learn = () => {
    const codes = ex.split(/[\s,;]+/).map((x) => x.trim().toUpperCase()).filter((x) => /^[A-Z]{0,4}\d{3,12}$/.test(x));
    if (!codes.length) return;
    const L = codes.map((c) => c.match(/^[A-Z]*/)![0].length), D = codes.map((c) => c.length - c.match(/^[A-Z]*/)![0].length);
    set(Math.min(...L), Math.max(...L), Math.min(...D), Math.max(...D));
  };
  const sample = (n: number, k: number) => "ABCD".slice(0, n) + "123456789012".slice(0, k);
  const pick = (val: number, lo: number, hi: number, on: (x: number) => void, label: string) => (
    <select className="ctl-select !bg-pm-surface !px-3 ring-1 ring-pm-border" value={val} onChange={(e) => on(Number(e.target.value))} aria-label={label}>
      {Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((n) => <option key={n} value={n}>{n}</option>)}</select>
  );
  return (
    <div className="space-y-3">
      <span className="ctl-field-label">A client code is</span>
      {m ? (
        <div className="rounded-xl bg-pm-surface2 p-3">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-2 text-[14px] text-pm-text">
            {pick(l1, 0, 4, (x) => set(x, Math.max(x, l2), d1, d2), "fewest letters")}<span className="text-pm-muted">to</span>
            {pick(l2, 0, 4, (x) => set(Math.min(l1, x), x, d1, d2), "most letters")}<b>letters</b><span className="text-pm-muted">, then</span>
            {pick(d1, 3, 12, (x) => set(l1, l2, x, Math.max(x, d2)), "fewest digits")}<span className="text-pm-muted">to</span>
            {pick(d2, 3, 12, (x) => set(l1, l2, Math.min(d1, x), x), "most digits")}<b>digits</b>
          </div>
          <div className="mt-2 text-[12.5px] text-pm-muted">Matches codes like <b className="font-mono text-pm-accent">{sample(l1, d1)}</b> … <b className="font-mono text-pm-accent">{sample(l2, d2)}</b></div>
        </div>
      ) : <p className="rounded-xl bg-amber-500/10 px-3 py-2 text-[12.5px] text-amber-700 dark:text-amber-400">A custom pattern is in use (see Advanced). Learn from examples to switch back to the simple form.</p>}
      <div className="flex flex-wrap gap-2">
        <input className={`${pmInput} min-w-[200px] flex-1`} value={ex} onChange={(e) => setEx(e.target.value)} placeholder="Or paste a few real codes: A124468, AB12345" aria-label="Example client codes" data-testid="code-examples" />
        <button type="button" className={`${pmBtn} bg-pm-accentbg text-pm-accent`} onClick={learn} data-testid="code-learn">Learn from these</button>
      </div>
      <Advanced open={adv} setOpen={setAdv} value={pattern} onChange={onChange} hint="Regular expression (for specialists)" />
    </div>
  );
}

const VERSION_PRESETS: [string, string, string][] = [
  ["(?i)\\bv(?:ersion)?\\s*[:=]?\\s*v?(\\d+(?:\\.\\d+){1,3})\\b", "After the word “version” or a “v”", "Version 2.4.0 · v2.4.0 · version: 2.4.0.1"],
  ["\\b(\\d+\\.\\d+\\.\\d+(?:\\.\\d+)?)\\b", "Any number with 3 or 4 parts", "2.4.0 · 2.4.0.1 anywhere on the line"],
];

/** How a version appears in the log line: pick a common form; custom patterns stay possible under Advanced. */
function VersionShape({ pattern, onChange }: { pattern: string; onChange: (p: string) => void }) {
  const known = VERSION_PRESETS.findIndex(([rx]) => rx === pattern);
  const [adv, setAdv] = useState(known < 0 && !!pattern);
  return (
    <div className="space-y-2">
      <span className="ctl-field-label">The version is written</span>
      {VERSION_PRESETS.map(([rx, title, ex]) => (
        <button key={title} type="button" onClick={() => onChange(rx)} aria-pressed={pattern === rx}
          className={`flex w-full items-start gap-3 rounded-xl border p-3 text-left ${pattern === rx ? "border-pm-accent bg-pm-accentbg" : "border-pm-border bg-pm-surface2"}`}>
          <span className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border-2 ${pattern === rx ? "border-pm-accent" : "border-pm-muted"}`}>{pattern === rx && <i className="h-2 w-2 rounded-full bg-pm-accent" />}</span>
          <span><span className="block text-[13.5px] font-semibold text-pm-text">{title}</span><span className="block font-mono text-[12px] text-pm-muted">{ex}</span></span>
        </button>
      ))}
      {known < 0 && pattern && <p className="text-[12.5px] text-amber-700 dark:text-amber-400">A custom pattern is in use (see Advanced).</p>}
      <Advanced open={adv} setOpen={setAdv} value={pattern} onChange={onChange} hint="Regular expression; the part in ( ) is the version" />
    </div>
  );
}

function Advanced({ open, setOpen, value, onChange, hint }: { open: boolean; setOpen: (v: boolean) => void; value: string; onChange: (v: string) => void; hint: string }) {
  return (
    <div>
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[12.5px] font-semibold text-pm-muted hover:text-pm-text" aria-expanded={open}>
        <ChevronDown className={`h-4 w-4 transition ${open ? "rotate-180" : ""}`} />Advanced</button>
      {open && <label className="mt-2 block"><span className="mb-1 block text-[12px] text-pm-muted">{hint}</span>
        <input className={`${pmInput} font-mono text-[12.5px]`} value={value} onChange={(e) => onChange(e.target.value)} aria-label={hint} /></label>}
    </div>
  );
}
