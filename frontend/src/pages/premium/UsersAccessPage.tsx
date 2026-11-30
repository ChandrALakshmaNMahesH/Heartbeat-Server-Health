import { useEffect, useState } from "react";
import { Building, KeyRound, Pencil, Plus, ShieldCheck, Trash2, UserRound, X } from "lucide-react";
import { api } from "@/api/client";
import { useFetch } from "@/hooks/useApi";
import { useAction } from "@/hooks/useAction";
import { useAuth } from "@/contexts/AuthContext";
import { useLive } from "@/layouts/PremiumLayout";
import { fmtElapsed, secondsSince } from "@/live/time";
import type { Page, Role, User } from "@/types";

const ROLE_LABEL: Record<string, string> = {
  SUPER_ADMIN: "Modern Algos admin", VIEWER: "User", BROKER_ADMIN: "Broker admin", OPERATOR: "User",
};
const GRANTS: [string, string][] = [["server_health", "Server Health"], ["logs", "Logs"], ["alerts_ack", "Acknowledge alerts"]];
export const pmInput = "h-10 w-full rounded-xl border border-pm-border bg-pm-surface2 px-3 text-[14px] text-pm-text placeholder:text-pm-muted focus:border-pm-accent focus:outline-none focus:ring-2 focus:ring-pm-accentbg disabled:opacity-60";
export const pmBtn = "flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-[13.5px] font-semibold transition disabled:opacity-50";

/** Who can sign in, and which brokers' dashboards each person sees. */
export default function UsersAccessPage() {
  const { user: me } = useAuth();
  const { brokers } = useLive();
  const isSuper = me?.role === "SUPER_ADMIN";
  const users = useFetch<Page<User>>("/users", { page_size: 200, sort: "username", order: "asc" });
  const [editing, setEditing] = useState<User | null | undefined>(undefined);
  const [deleting, setDeleting] = useState<User | null>(null);
  const { busy, run } = useAction();
  const bname = (id: number) => brokers.find((b) => b.id === id)?.name || `#${id}`;

  return (
    <div className="mx-auto max-w-[1100px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[26px] font-extrabold tracking-tight text-pm-text">Users & Access</h1>
          <p className="mt-1 text-[14px] text-pm-muted">{isSuper
            ? "Modern Algos admin → broker admins (their own broker only) → users. Users see heartbeats; Server Health, logs and acknowledging alerts need approval."
            : "The users of your broker. They see heartbeats; tick Server Health, Logs or Acknowledge alerts to give them more. Requests for access also arrive in Requests."}</p>
        </div>
        <button onClick={() => setEditing(null)} className={`${pmBtn} bg-pm-accent text-white hover:brightness-110`}><Plus className="h-4 w-4" />Add user</button>
      </div>

      <div className="pm-card overflow-hidden">
        {users.loading && !users.data ? <div className="p-10 text-center text-pm-muted">Loading…</div>
          : users.error ? <div className="p-10 text-center text-pm-bad">{users.error}</div> : (
          <ul className="divide-y divide-pm-border">
            {users.data?.items.map((u) => (
              <li key={u.id} className="flex flex-wrap items-center gap-4 px-5 py-4" data-testid={`user-${u.username}`}>
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-pm-accentbg text-[13px] font-bold text-pm-accent">{u.username.slice(0, 2).toUpperCase()}</div>
                <div className="min-w-[160px] flex-1">
                  <div className="font-semibold text-pm-text">{u.full_name || u.username}</div>
                  <div className="text-[12.5px] text-pm-muted">{u.username}{u.last_login_at ? ` · last sign-in ${fmtElapsed(secondsSince(u.last_login_at))}` : " · never signed in"}</div>
                </div>
                <span className={`rounded-lg px-2.5 py-1 text-[12px] font-bold ${u.role === "SUPER_ADMIN" ? "bg-pm-accentbg text-pm-accent" : "bg-pm-surface2 text-pm-muted"}`}>{ROLE_LABEL[u.role] || u.role}</span>
                <div className="min-w-[180px] flex-[1.3] text-[13px] text-pm-text">
                  {(u.role === "VIEWER" || u.role === "OPERATOR") && <div className="mb-1 flex flex-wrap gap-1">{GRANTS.map(([g, l]) => (u.grants ?? []).includes(g) && <span key={g} className="rounded-md bg-pm-okbg px-1.5 py-0.5 text-[11px] font-bold text-pm-ok">{l}</span>)}
                    {!(u.grants ?? []).length && <span className="text-[11.5px] text-pm-muted">Heartbeats only</span>}</div>}
                  {u.role === "SUPER_ADMIN" ? <span className="text-pm-muted">All brokers</span>
                    : u.broker_access.length ? u.broker_access.map((a) => bname(a.broker_id)).join(", ")
                    : <span className="text-pm-bad">No brokers — sees nothing</span>}
                </div>
                <span className={`rounded-lg px-2.5 py-1 text-[12px] font-bold ${!u.is_active ? "bg-pm-badbg text-pm-bad" : u.locked ? "bg-amber-500/15 text-amber-800 dark:text-amber-400" : "bg-pm-okbg text-pm-ok"}`}>
                  {!u.is_active ? "Disabled" : u.locked ? "Locked" : "Active"}
                </span>
                <div className="flex gap-1">
                  <button onClick={() => setEditing(u)} className="rounded-lg p-2 text-pm-muted hover:bg-pm-surface2 hover:text-pm-text" aria-label={`Edit ${u.username}`}><Pencil className="h-4 w-4" /></button>
                  {u.id !== me?.id && <button onClick={() => setDeleting(u)} className="rounded-lg p-2 text-pm-muted hover:bg-pm-badbg hover:text-pm-bad" aria-label={`Delete ${u.username}`}><Trash2 className="h-4 w-4" /></button>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {editing !== undefined && <UserDialog user={editing} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); void users.reload(); }} />}
      {deleting && (
        <Dialog title="Delete user?" onClose={() => setDeleting(null)} footer={<>
          <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} onClick={() => setDeleting(null)}>Cancel</button>
          <button className={`${pmBtn} bg-pm-bad text-white`} disabled={busy} onClick={async () => {
            if (await run(() => api.delete(`/users/${deleting.id}`), "User deleted")) { setDeleting(null); void users.reload(); }
          }}>Delete</button>
        </>}>
          <p className="text-[14px] text-pm-text"><b>{deleting.username}</b> will no longer be able to sign in.</p>
        </Dialog>
      )}
    </div>
  );
}

function UserDialog({ user, onClose, onSaved }: { user: User | null; onClose: () => void; onSaved: () => void }) {
  const { user: me } = useAuth();
  const isSuper = me?.role === "SUPER_ADMIN";
  const all = useLive().brokers;
  const brokers = isSuper ? all : all.filter((b) => me?.brokers.some((x) => x.id === b.id));
  const [email, setEmail] = useState(user?.email || "");
  const [grants, setGrants] = useState<Set<string>>(new Set(user?.grants ?? []));
  const [username, setUsername] = useState(user?.username || "");
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>(user?.role || "VIEWER");
  const [active, setActive] = useState(user?.is_active ?? true);
  const [access, setAccess] = useState<Set<number>>(new Set(user?.broker_access.map((a) => a.broker_id) || []));
  const { busy, run } = useAction();
  useEffect(() => { if (user?.role === "SUPER_ADMIN") setAccess(new Set()); }, [user]);
  const isAdmin = role === "SUPER_ADMIN";
  const pwOk = password.length >= 10 && /[A-Za-z]/.test(password) && /\d/.test(password);
  const canSave = user ? (!password || pwOk) : !!username.trim() && pwOk;

  async function save() {
    const body: Record<string, unknown> = {
      full_name: fullName || null, email: email.trim() || null, role, is_active: active,
      broker_access: isAdmin ? [] : [...access].map((id) => ({ broker_id: id, can_approve: role === "BROKER_ADMIN" })),
      grants: role === "VIEWER" || role === "OPERATOR" ? [...grants] : [],
    };
    if (password) body.password = password;
    if (user?.locked) body.unlock = true;
    const payload: Record<string, unknown> = user ? body : { ...body, username: username.trim() };
    const ok = await run(() => (user ? api.put(`/users/${user.id}`, payload) : api.post("/users", payload)),
      user ? "User updated" : "User added");
    if (ok) onSaved();
  }
  const toggle = (id: number) => setAccess((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  return (
    <Dialog title={user ? `Edit ${user.username}` : "Add user"} onClose={onClose} footer={<>
      <button className={`${pmBtn} bg-pm-surface2 text-pm-text`} onClick={onClose}>Cancel</button>
      <button className={`${pmBtn} bg-pm-accent text-white`} disabled={busy || !canSave} onClick={() => void save()}>Save</button>
    </>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Username</span>
          <input className={pmInput} value={username} disabled={!!user} onChange={(e) => setUsername(e.target.value)} autoFocus={!user} /></label>
        <label className="block"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Full name</span>
          <input className={pmInput} value={fullName} onChange={(e) => setFullName(e.target.value)} /></label>
        <label className="block sm:col-span-2"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">Email (for requests and replies)</span>
          <input className={pmInput} type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" /></label>
        <label className="block sm:col-span-2"><span className="mb-1 block text-[12.5px] font-semibold text-pm-muted">
          {user ? "New password (leave empty to keep)" : "Temporary password"}</span>
          <input className={pmInput} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <span className={`mt-1 block text-[12px] ${password && !pwOk ? "text-pm-bad" : "text-pm-muted"}`}>At least 10 characters with letters and digits. They will be asked to change it at first sign-in.</span></label>
      </div>

      <div className="mt-5 text-[12.5px] font-semibold text-pm-muted">Access</div>
      <div className={`mt-2 grid gap-2 ${isSuper ? "sm:grid-cols-3" : "sm:grid-cols-1"}`}>
        {([["VIEWER", UserRound, "User", "Heartbeats of the brokers ticked below; more only when approved"],
           ["BROKER_ADMIN", Building, "Broker admin", "Their own broker: its users, requests and approvals"],
           ["SUPER_ADMIN", ShieldCheck, "Modern Algos admin", "All brokers, all settings, every user"]] as const).filter(([r]) => isSuper || r === "VIEWER").map(([r, Icon, label, hint]) => (
          <button key={r} type="button" onClick={() => setRole(r)} aria-pressed={role === r}
            className={`flex items-start gap-3 rounded-xl border p-3 text-left ${role === r ? "border-pm-accent bg-pm-accentbg" : "border-pm-border bg-pm-surface2"}`}>
            <Icon className={`mt-0.5 h-5 w-5 ${role === r ? "text-pm-accent" : "text-pm-muted"}`} />
            <span><span className="block font-semibold text-pm-text">{label}</span><span className="text-[12.5px] text-pm-muted">{hint}</span></span>
          </button>
        ))}
      </div>
      {role === "OPERATOR" && <p className="mt-2 text-[12.5px] text-pm-muted">Current role: Operator (a user). Choosing another role replaces it.</p>}
      {(role === "VIEWER" || role === "OPERATOR") && (
        <>
          <div className="mt-5 text-[12.5px] font-semibold text-pm-muted">Approved extras</div>
          <div className="mt-2 flex flex-wrap gap-2">{GRANTS.map(([g, l]) => {
            const on = grants.has(g);
            return <button key={g} type="button" aria-pressed={on} data-testid={`grant-${g}`} onClick={() => setGrants((x) => { const n = new Set(x); on ? n.delete(g) : n.add(g); return n; })}
              className={`rounded-lg px-3 py-1.5 text-[13px] font-semibold ${on ? "bg-pm-ok text-white" : "bg-pm-surface2 text-pm-muted hover:text-pm-text"}`}>{on ? "✓ " : ""}{l}</button>;
          })}</div>
        </>
      )}

      {!isAdmin && (
        <>
          <div className="mt-5 text-[12.5px] font-semibold text-pm-muted">{role === "BROKER_ADMIN" ? "Broker(s) this admin manages" : "Brokers this person can see"}</div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {brokers.map((b) => (
              <label key={b.id} className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-2.5 ${access.has(b.id) ? "border-pm-accent bg-pm-accentbg" : "border-pm-border bg-pm-surface2"}`}>
                <input type="checkbox" className="h-4 w-4 accent-[var(--pm-accent)]" checked={access.has(b.id)} onChange={() => toggle(b.id)} />
                <span className="font-medium text-pm-text">{b.name}</span>
              </label>
            ))}
            {!brokers.length && <span className="text-[13px] text-pm-muted">No brokers have been detected yet.</span>}
          </div>
        </>
      )}

      {user && (
        <label className="mt-5 flex cursor-pointer items-center gap-3 text-[14px] text-pm-text">
          <input type="checkbox" className="h-4 w-4" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Account active <span className="text-[12.5px] text-pm-muted">(untick to block sign-in immediately)</span>
        </label>
      )}
      {user?.locked && <p className="mt-2 flex items-center gap-1.5 text-[12.5px] text-amber-700 dark:text-amber-400"><KeyRound className="h-3.5 w-3.5" />Locked after wrong passwords — saving unlocks it.</p>}
    </Dialog>
  );
}

export function Dialog({ title, onClose, footer, children }: { title: string; onClose: () => void; footer: React.ReactNode; children: React.ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/50 p-4 sm:items-center" role="dialog" aria-modal="true" aria-label={title}>
      <div className="pm-card w-full max-w-[620px] p-0">
        <div className="flex items-center justify-between border-b border-pm-border px-5 py-4">
          <h2 className="text-[17px] font-bold text-pm-text">{title}</h2>
          <button onClick={onClose} className="rounded-lg p-1 text-pm-muted hover:text-pm-text" aria-label="Close"><X className="h-5 w-5" /></button>
        </div>
        <div className="max-h-[70vh] overflow-y-auto px-5 py-5">{children}</div>
        <div className="flex justify-end gap-2 border-t border-pm-border px-5 py-3">{footer}</div>
      </div>
    </div>
  );
}
