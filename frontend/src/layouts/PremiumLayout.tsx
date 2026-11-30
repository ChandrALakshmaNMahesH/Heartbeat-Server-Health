import { useMemo, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useOutletContext } from "react-router-dom";
import { Activity, BellRing, MailPlus, MessagesSquare, Building2, Cpu, Gauge, Layers, ServerCog, Users, UserSquare, Database, LayoutGrid, LogOut, Menu, Moon, PanelLeftClose, PanelLeftOpen, RefreshCw, Settings, Sun, WifiOff, X } from "lucide-react";
import { LogoMark } from "@/components/premium/Logo";
import { Logo } from "@/components/premium/Logo";
import { Intro } from "@/components/premium/Intro";
import { RequestHost, openRequest, useRequestSummary } from "@/components/premium/Requests";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { useLiveStream } from "@/live/useLiveStream";
import { fmtStamp, useNow } from "@/live/time";
import type { Connection, LiveApp, LiveBroker, LiveSnapshot } from "@/live/types";

export interface Live {
  ready: boolean;
  apps: LiveApp[];
  brokers: LiveBroker[];
  esStatus: LiveSnapshot["elasticsearch"];
  worker: LiveSnapshot["worker"];
  defaults: LiveSnapshot["defaults"] | null;
  tz: string;
  pendingUnresolved: number;
  connection: Connection;
  error: string | null;
  reconnect: () => void;
}

export const useLive = () => useOutletContext<Live>();

const EMPTY_APPS: LiveApp[] = [];
const EMPTY_BROKERS: LiveBroker[] = [];

/** Premium shell: sidebar with auto-discovered brokers, ES status, theme switch.
 *  All monitoring data arrives over one Server-Sent Events stream (no polling). */
export function PremiumLayout() {
  const { user, logout, can } = useAuth();
  const { theme, toggle } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const [slim, setSlimState] = useState(() => { try { return localStorage.getItem("pm.sidebar.slim") === "1"; } catch { return false; } });
  const setSlim = (v: boolean) => { setSlimState(v); try { localStorage.setItem("pm.sidebar.slim", v ? "1" : "0"); } catch { /* per-browser only */ } };
  const { snapshot, connection, error, lastMessageAt, lastCycleAt, retryAt, reconnect } = useLiveStream(!!user);
  const tz = snapshot?.defaults.display_timezone || "Asia/Kolkata";

  const live = useMemo<Live>(() => ({
    ready: !!snapshot,
    apps: snapshot?.applications ?? EMPTY_APPS,
    brokers: snapshot?.brokers ?? EMPTY_BROKERS,
    esStatus: snapshot?.elasticsearch ?? "UNKNOWN",
    worker: snapshot?.worker ?? "NOT_STARTED",
    defaults: snapshot?.defaults ?? null,
    tz,
    pendingUnresolved: snapshot?.pending_unresolved ?? 0,
    connection, error, reconnect,
  }), [snapshot, tz, connection, error, reconnect]);
  const { brokers, esStatus } = live;
  const reqs = useRequestSummary();
  const waiting = reqs.data?.waiting ?? 0;
  const canSH = can("server_health.read"), canLogs = can("logs.read");
  const roleName = user?.role === "SUPER_ADMIN" ? "Modern Algos admin" : user?.role === "BROKER_ADMIN" ? "Broker admin" : "User";
  const { pathname } = useLocation();
  const subCls = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2 rounded-lg py-1.5 pl-3 pr-2 text-[13px] font-medium transition ${isActive ? "bg-pm-surface2 text-pm-text" : "text-pm-muted hover:text-pm-text"}`;

  const navCls = ({ isActive }: { isActive: boolean }) =>
    `group flex items-center gap-2.5 rounded-xl px-3 py-2 text-[13.5px] font-medium transition ${isActive ? "bg-pm-accentbg text-pm-accent" : "text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"}`;

  const sidebar = (
    <aside className="flex h-full w-[264px] flex-col border-r border-pm-border bg-pm-side">
      <div className="flex items-center justify-between gap-2 px-4 pb-1 pt-4">
        <Logo className="flex-1" />
        <button className="rounded-lg p-1 text-pm-muted lg:hidden" onClick={() => setMenuOpen(false)} aria-label="Close menu"><X className="h-5 w-5" /></button>
      </div>
      <div className="px-5 pb-3 pt-1.5 text-[10.5px] font-bold uppercase tracking-[.18em] text-pm-muted">Heartbeat & Server Health</div>
      <nav className="flex-1 overflow-y-auto px-3">
        {(() => {
          const ovOpen = pathname === "/" || pathname === "/heartbeat" || pathname === "/servers";
          return (
            <div>
              <NavLink to="/" className={() => navCls({ isActive: ovOpen })} onClick={() => setMenuOpen(false)} data-testid="nav-overview"><LayoutGrid className="h-[18px] w-[18px]" />Overview</NavLink>
              {ovOpen && (
                <div className="mb-1 ml-[22px] mt-0.5 space-y-0.5 border-l border-pm-border pl-2.5">
                  <NavLink to="/heartbeat" end className={subCls} onClick={() => setMenuOpen(false)} data-testid="nav-overview-heartbeat"><Activity className="h-4 w-4" />Heartbeat</NavLink>
                  {canSH && <NavLink to="/servers" end className={subCls} onClick={() => setMenuOpen(false)} data-testid="nav-overview-servers"><Gauge className="h-4 w-4" />Server Health</NavLink>}
                </div>
              )}
            </div>
          );
        })()}
        <div className="mb-1.5 mt-5 flex items-center justify-between px-3 text-[10.5px] font-bold uppercase tracking-[.16em] text-pm-muted">
          <span>Brokers</span><span className="rounded-md bg-pm-surface2 px-1.5 py-0.5 text-[10.5px]">{brokers.length}</span>
        </div>
        {brokers.map((b) => {
          const base = `/broker/${encodeURIComponent(b.code)}`;
          const open = pathname === base || pathname.startsWith(base + "/");
          const health = canSH && ((b.servers ?? 0) > 0 || can("settings.manage"));
          return (
            <div key={b.id}>
              <NavLink to={base} className={navCls} onClick={() => setMenuOpen(false)} data-testid={`nav-${b.code}`}>
                <Building2 className="h-[18px] w-[18px] shrink-0" />
                <span className="flex-1 truncate">{b.name}</span>
                {!!b.down && <span className="rounded-md bg-pm-badbg px-1.5 text-[11px] font-bold text-pm-bad">{b.down}</span>}
                <span className={`h-2 w-2 shrink-0 rounded-full ${b.down ? "bg-pm-bad" : b.up ? "bg-pm-ok" : "bg-pm-unk"}`} title={b.down ? `${b.down} down` : b.up ? "all running" : "awaiting heartbeats"} />
              </NavLink>
              {open && (
                <div className="mb-1 ml-[22px] mt-0.5 space-y-0.5 border-l border-pm-border pl-2.5">
                  <NavLink to={base} end className={subCls} onClick={() => setMenuOpen(false)} data-testid={`nav-${b.code}-overview`}><LayoutGrid className="h-4 w-4" />Overview</NavLink>
                  <NavLink to={`${base}/heartbeat`} className={subCls} onClick={() => setMenuOpen(false)} data-testid={`nav-${b.code}-heartbeat`}><Activity className="h-4 w-4" />Heartbeat</NavLink>
                  {health && <NavLink to={`${base}/servers`} className={subCls} onClick={() => setMenuOpen(false)} data-testid={`nav-${b.code}-servers`}>
                    <Gauge className="h-4 w-4" /><span className="flex-1">Server Health</span>
                    {!!b.servers && <span className="rounded-md bg-pm-surface2 px-1.5 text-[11px] font-bold text-pm-muted">{b.servers}</span>}
                  </NavLink>}
                  {canLogs && <NavLink to={`${base}/clients`} className={subCls} onClick={() => setMenuOpen(false)} data-testid={`nav-${b.code}-clients`}><UserSquare className="h-4 w-4" />Logs</NavLink>}
                </div>
              )}
            </div>
          );
        })}
        {!brokers.length && <div className="px-3 py-2 text-[12.5px] text-pm-muted">{live.ready ? "Brokers appear here automatically when their logs are discovered." : "Loading…"}</div>}
        <div className="mb-1.5 mt-5 px-3 text-[10.5px] font-bold uppercase tracking-[.16em] text-pm-muted">Insights</div>
        <NavLink to="/versions" className={navCls} onClick={() => setMenuOpen(false)} data-testid="nav-versions"><Layers className="h-[18px] w-[18px]" />Application Versions</NavLink>
        <NavLink to="/reports" className={navCls} onClick={() => setMenuOpen(false)} data-testid="nav-reports"><BellRing className="h-[18px] w-[18px]" />Reports &amp; Alerts</NavLink>
        <NavLink to="/requests" className={navCls} onClick={() => setMenuOpen(false)} data-testid="nav-requests"><MessagesSquare className="h-[18px] w-[18px]" /><span className="flex-1">Requests</span>
          {!!waiting && <span key={waiting} className="ma-badge-pop rounded-md bg-pm-bad px-1.5 text-[11px] font-bold text-white">{waiting}</span>}</NavLink>
        <div className="mb-1.5 mt-5 px-3 text-[10.5px] font-bold uppercase tracking-[.16em] text-pm-muted">Status & Access</div>
        <div className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-[13.5px] text-pm-muted">
          <Database className="h-[18px] w-[18px]" /><span className="flex-1">Elasticsearch</span>
          <span className={`rounded-md px-2 py-0.5 text-[11px] font-bold ${esStatus === "UP" ? "bg-pm-okbg text-pm-ok" : esStatus === "DOWN" ? "bg-pm-badbg text-pm-bad" : "bg-pm-unkbg text-pm-unk"}`}>
            {esStatus === "UP" ? "Connected" : esStatus === "DOWN" ? "Disconnected" : "Checking"}
          </span>
        </div>
        <div className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-[13.5px] text-pm-muted">
          <Cpu className="h-[18px] w-[18px]" /><span className="flex-1">Monitoring engine</span>
          <span className={`rounded-md px-2 py-0.5 text-[11px] font-bold ${live.worker === "RUNNING" ? "bg-pm-okbg text-pm-ok" : live.ready ? "bg-pm-badbg text-pm-bad" : "bg-pm-unkbg text-pm-unk"}`}>
            {live.worker === "RUNNING" ? "Running" : live.ready ? "Stopped" : "Checking"}
          </span>
        </div>
        {can("settings.manage") && (
          <NavLink to="/servers/setup" className={navCls} onClick={() => setMenuOpen(false)} data-testid="nav-setup"><ServerCog className="h-[18px] w-[18px]" /><span className="flex-1">Server Health Setup</span></NavLink>
        )}
        {can("users.manage") && (
          <NavLink to="/users" className={navCls} onClick={() => setMenuOpen(false)}><Users className="h-[18px] w-[18px]" /><span className="flex-1">Users & Access</span></NavLink>
        )}
        <NavLink to="/settings" className={navCls} onClick={() => setMenuOpen(false)}><Settings className="h-[18px] w-[18px]" />
          <span className="flex-1">{can("settings.manage") ? "Settings" : "My Account"}</span></NavLink>
      </nav>
      <div className="border-t border-pm-border p-3">
        <button onClick={toggle} className="mb-2 flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-[13.5px] font-medium text-pm-muted hover:bg-pm-surface2 hover:text-pm-text">
          {theme === "dark" ? <Sun className="h-[18px] w-[18px]" /> : <Moon className="h-[18px] w-[18px]" />}
          {theme === "dark" ? "Light mode" : "Dark mode"}
        </button>
        <div className="flex items-center gap-2.5 rounded-xl bg-pm-surface2 px-3 py-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-pm-accentbg text-[12px] font-bold text-pm-accent">{user?.username.slice(0, 2).toUpperCase()}</div>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-[13px] font-semibold text-pm-text">{user?.full_name || user?.username}</div>
            <div className="text-[11px] text-pm-muted">{roleName}</div>
          </div>
          <button onClick={() => void logout()} className="rounded-lg p-1.5 text-pm-muted hover:text-pm-text" title="Sign out" aria-label="Sign out"><LogOut className="h-4 w-4" /></button>
        </div>
      </div>
    </aside>
  );

  /** Minimised side panel: icons only, names on hover. */
  const railCls = ({ isActive }: { isActive: boolean }) =>
    `relative grid h-11 w-11 place-items-center rounded-xl transition ${isActive ? "bg-pm-accentbg text-pm-accent" : "text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"}`;
  const rail = (
    <aside className="flex h-full w-[76px] flex-col items-center border-r border-pm-border bg-pm-side py-3" data-testid="sidebar-slim">
      <div className="mb-2 grid h-12 w-12 place-items-center rounded-2xl bg-white ring-1 ring-black/5"><LogoMark size={34} /></div>
      <button onClick={() => setSlim(false)} className="mb-2 grid h-9 w-9 place-items-center rounded-lg text-pm-muted hover:bg-pm-surface2 hover:text-pm-text" title="Expand the side panel" aria-label="Expand the side panel" data-testid="sidebar-expand"><PanelLeftOpen className="h-5 w-5" /></button>
      <nav className="flex w-full flex-1 flex-col items-center gap-1 overflow-y-auto px-2" aria-label="Main">
        <NavLink to="/" end className={() => railCls({ isActive: pathname === "/" || pathname === "/heartbeat" || pathname === "/servers" })} title="Overview" aria-label="Overview"><LayoutGrid className="h-[19px] w-[19px]" /></NavLink>
        <div className="my-1.5 h-px w-8 bg-pm-border" />
        {brokers.map((b) => {
          const base = `/broker/${encodeURIComponent(b.code)}`;
          return (
            <NavLink key={b.id} to={base} className={() => railCls({ isActive: pathname === base || pathname.startsWith(base + "/") })}
              title={`${b.name}${b.down ? ` — ${b.down} stopped` : ""}`} aria-label={b.name} data-testid={`rail-${b.code}`}>
              <span className="text-[12.5px] font-bold">{b.name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase()}</span>
              <span className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ring-2 ring-pm-side ${b.down ? "bg-pm-bad" : b.up ? "bg-pm-ok" : "bg-pm-unk"}`} />
            </NavLink>
          );
        })}
        <div className="my-1.5 h-px w-8 bg-pm-border" />
        <NavLink to="/versions" className={railCls} title="Application Versions" aria-label="Application Versions"><Layers className="h-[19px] w-[19px]" /></NavLink>
        <NavLink to="/reports" className={railCls} title="Reports & Alerts" aria-label="Reports & Alerts"><BellRing className="h-[19px] w-[19px]" /></NavLink>
        <NavLink to="/requests" className={railCls} title="Requests" aria-label="Requests"><MessagesSquare className="h-[19px] w-[19px]" />
          {!!waiting && <span key={waiting} className="ma-badge-pop absolute right-1 top-1 min-w-[16px] rounded-full bg-pm-bad px-1 text-[10px] font-bold leading-4 text-white">{waiting}</span>}</NavLink>
        {can("settings.manage") && <NavLink to="/servers/setup" className={railCls} title="Server Health Setup" aria-label="Server Health Setup"><ServerCog className="h-[19px] w-[19px]" /></NavLink>}
        {can("users.manage") && <NavLink to="/users" className={railCls} title="Users & Access" aria-label="Users & Access"><Users className="h-[19px] w-[19px]" /></NavLink>}
        <NavLink to="/settings" className={railCls} title={can("settings.manage") ? "Settings" : "My Account"} aria-label="Settings"><Settings className="h-[19px] w-[19px]" /></NavLink>
        <div className="my-1.5 h-px w-8 bg-pm-border" />
        <span className="relative grid h-9 w-9 place-items-center text-pm-muted" title={`Elasticsearch: ${esStatus === "UP" ? "connected" : esStatus === "DOWN" ? "disconnected" : "checking"}`}>
          <Database className="h-[18px] w-[18px]" /><span className={`absolute right-1 top-1 h-2 w-2 rounded-full ${esStatus === "UP" ? "bg-pm-ok" : esStatus === "DOWN" ? "bg-pm-bad" : "bg-pm-unk"}`} /></span>
        <span className="relative grid h-9 w-9 place-items-center text-pm-muted" title={`Monitoring engine: ${live.worker === "RUNNING" ? "running" : "stopped"}`}>
          <Cpu className="h-[18px] w-[18px]" /><span className={`absolute right-1 top-1 h-2 w-2 rounded-full ${live.worker === "RUNNING" ? "bg-pm-ok" : "bg-pm-bad"}`} /></span>
      </nav>
      <button onClick={toggle} className="mt-2 grid h-10 w-10 place-items-center rounded-xl text-pm-muted hover:bg-pm-surface2 hover:text-pm-text" title={theme === "dark" ? "Light mode" : "Dark mode"} aria-label="Toggle theme">
        {theme === "dark" ? <Sun className="h-[18px] w-[18px]" /> : <Moon className="h-[18px] w-[18px]" />}</button>
      <button onClick={() => void logout()} className="mt-1 grid h-10 w-10 place-items-center rounded-full bg-pm-accentbg text-[12px] font-bold text-pm-accent" title={`${user?.full_name || user?.username} — sign out`} aria-label="Sign out">{user?.username.slice(0, 2).toUpperCase()}</button>
    </aside>
  );

  return (
    <div className="pm-root flex min-h-screen bg-pm-bg text-pm-text">
      <div className="sticky top-0 hidden h-screen lg:block">{slim ? rail : sidebar}</div>
      {menuOpen && (
        <div className="pm-root fixed inset-0 z-50 flex lg:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setMenuOpen(false)} />
          <div className="relative h-full">{sidebar}</div>
        </div>
      )}
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-pm-border bg-pm-bg/90 px-4 py-3 backdrop-blur sm:px-8">
          <button className="rounded-lg p-1.5 text-pm-muted lg:hidden" onClick={() => setMenuOpen(true)} aria-label="Open menu"><Menu className="h-5 w-5" /></button>
          <button className="hidden rounded-lg p-1.5 text-pm-muted hover:bg-pm-surface2 hover:text-pm-text lg:block" onClick={() => setSlim(!slim)} data-testid="sidebar-toggle"
            aria-label={slim ? "Expand the side panel" : "Minimise the side panel"} title={slim ? "Expand the side panel" : "Minimise the side panel"}>
            {slim ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}</button>
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            {(
              <button onClick={() => openRequest()} className="flex items-center gap-1.5 rounded-xl bg-pm-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:brightness-110" title={`Send a request to ${reqs.data?.to ?? "your admin"}`} data-testid="request-btn">
                <MailPlus className="h-4 w-4" /><span className="hidden sm:inline">{user?.role === "SUPER_ADMIN" || user?.role === "BROKER_ADMIN" ? "Message" : "Request"}</span></button>
            )}
            <ConnectionPill connection={connection} retryAt={retryAt} />
            <span className="hidden text-[12.5px] text-pm-muted md:inline" title="Time of the latest monitoring check received">
              Updated {fmtStamp(lastCycleAt || lastMessageAt?.toISOString() || null, tz).replace(/^\d{2} \w{3},? /, "")}
            </span>
            <button onClick={reconnect} className="flex items-center gap-1.5 rounded-xl border border-pm-border bg-pm-surface px-3 py-1.5 text-[13px] font-medium text-pm-text hover:border-pm-accent" title="Reconnect live updates now">
              <RefreshCw className={`h-4 w-4 ${connection === "connecting" ? "animate-spin" : ""}`} /><span className="hidden sm:inline">Reconnect</span>
            </button>
            <button onClick={toggle} className="rounded-xl border border-pm-border bg-pm-surface p-2 text-pm-text hover:border-pm-accent" aria-label="Toggle theme" title="Toggle theme">
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>
        {user?.must_change_password && (
          <div className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-pm-border bg-pm-accentbg px-4 py-3 text-[13.5px] text-pm-text sm:mx-8">
            <span>Your password was set by an administrator. Please choose your own password.</span>
            <NavLink to="/settings" className="font-semibold text-pm-accent">Change password →</NavLink>
          </div>
        )}
        {esStatus === "DOWN" && (
          <Banner tone="warn" theme={theme}>
            Elasticsearch connection problem{live.ready && snapshot?.elasticsearch_down_since ? ` since ${fmtStamp(snapshot.elasticsearch_down_since, tz)}` : ""} — statuses below are the last known values. Applications are not marked down because of this.
          </Banner>
        )}
        {live.ready && live.worker !== "RUNNING" && (
          <Banner tone="warn" theme={theme}>The monitoring engine is not running, so statuses are not being updated. Ask an administrator to check the ma-heartbeat-worker service.</Banner>
        )}
        {connection === "reconnecting" && (
          <Banner tone="bad" theme={theme}><WifiOff className="mr-2 inline h-4 w-4" />Live updates interrupted ({error || "connection lost"}). {live.ready ? "Showing the last data received; " : ""}reconnecting automatically.</Banner>
        )}
        <main key={pathname} className="ma-page px-4 py-6 sm:px-8"><Outlet context={live} /></main>
        <Intro />
        <RequestHost />
      </div>
    </div>
  );
}

function ConnectionPill({ connection, retryAt }: { connection: Connection; retryAt: number | null }) {
  const now = useNow();
  if (connection === "live") {
    return (
      <span className="flex items-center gap-2 text-[12px] font-bold tracking-[.14em] text-pm-ok" title="Receiving live updates">
        <span className="relative flex h-2.5 w-2.5"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-pm-ok opacity-60" /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-pm-ok" /></span>LIVE
      </span>
    );
  }
  const secs = retryAt ? Math.max(0, Math.ceil((retryAt - now) / 1000)) : null;
  return (
    <span className={`flex items-center gap-2 text-[12px] font-bold tracking-[.08em] ${connection === "reconnecting" ? "text-amber-700 dark:text-amber-400" : "text-pm-muted"}`}>
      <span className="h-2.5 w-2.5 rounded-full bg-current" />
      {connection === "reconnecting" ? `RECONNECTING${secs !== null ? ` ${secs}s` : ""}` : "CONNECTING"}
    </span>
  );
}

function Banner({ tone, theme, children }: { tone: "warn" | "bad"; theme: string; children: ReactNode }) {
  const color = tone === "warn" ? (theme === "dark" ? "#fcd34d" : "#92400e") : undefined;
  return (
    <div role="status" className={`mx-4 mt-4 rounded-xl border px-4 py-3 text-[13.5px] sm:mx-8 ${tone === "warn" ? "border-amber-400/40 bg-amber-500/10" : "border-pm-border bg-pm-badbg text-pm-bad"}`} style={color ? { color } : undefined}>
      {children}
    </div>
  );
}
