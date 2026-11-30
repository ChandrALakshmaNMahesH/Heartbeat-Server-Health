import { useEffect, useId, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, ChevronDown, ChevronRight, Inbox, Loader2, RefreshCw, X } from "lucide-react";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-[13px] text-ink-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className = "", pad = true }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-ink-100 px-4 py-2.5">
          <h2>{title}</h2>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={pad ? "p-4" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone = "default", onClick }: {
  label: string; value: ReactNode; hint?: ReactNode; tone?: "default" | "ok" | "bad" | "warn" | "muted"; onClick?: () => void;
}) {
  const toneCls = { default: "text-ink-900", ok: "text-ok-600", bad: "text-bad-600", warn: "text-warn-600", muted: "text-muted-600" }[tone];
  return (
    <button type="button" onClick={onClick} disabled={!onClick}
      className={`card flex flex-col items-start px-4 py-3 text-left ${onClick ? "hover:border-brand-200" : "cursor-default"}`}>
      <span className="text-[11.5px] font-medium uppercase tracking-wide text-ink-500">{label}</span>
      <span className={`mt-1 text-[22px] font-semibold tabular-nums ${toneCls}`}>{value}</span>
      {hint && <span className="mt-0.5 text-[12px] text-ink-500">{hint}</span>}
    </button>
  );
}

const STATUS_STYLES: Record<string, string> = {
  HEALTHY: "bg-ok-50 text-ok-700 ring-ok-100", UP: "bg-ok-50 text-ok-700 ring-ok-100", RUNNING: "bg-ok-50 text-ok-700 ring-ok-100",
  CONFIRMED: "bg-ok-50 text-ok-700 ring-ok-100", APPROVED: "bg-ok-50 text-ok-700 ring-ok-100", SENT: "bg-ok-50 text-ok-700 ring-ok-100",
  SUCCESS: "bg-ok-50 text-ok-700 ring-ok-100", RESOLVED: "bg-ink-100 text-ink-600 ring-ink-200",
  UNHEALTHY: "bg-bad-50 text-bad-700 ring-bad-100", DOWN: "bg-bad-50 text-bad-700 ring-bad-100", CRITICAL: "bg-bad-50 text-bad-700 ring-bad-100",
  CONFLICTING: "bg-bad-50 text-bad-700 ring-bad-100", FAILED: "bg-bad-50 text-bad-700 ring-bad-100", ERROR: "bg-bad-50 text-bad-700 ring-bad-100",
  REJECTED: "bg-bad-50 text-bad-700 ring-bad-100", OPEN: "bg-bad-50 text-bad-700 ring-bad-100", STALE: "bg-bad-50 text-bad-700 ring-bad-100",
  UNKNOWN: "bg-ink-100 text-ink-600 ring-ink-200", NOT_STARTED: "bg-ink-100 text-ink-600 ring-ink-200", NO_DATA: "bg-ink-100 text-ink-500 ring-ink-200",
  UNRESOLVED: "bg-warn-50 text-warn-700 ring-warn-100", WARNING: "bg-warn-50 text-warn-700 ring-warn-100", PENDING: "bg-warn-50 text-warn-700 ring-warn-100",
  PENDING_APPROVAL: "bg-warn-50 text-warn-700 ring-warn-100", RETRYING: "bg-warn-50 text-warn-700 ring-warn-100", PARTIAL: "bg-warn-50 text-warn-700 ring-warn-100",
  NOT_CONFIGURED: "bg-warn-50 text-warn-700 ring-warn-100", UNMAPPED: "bg-warn-50 text-warn-700 ring-warn-100",
  PROBABLE: "bg-brand-50 text-brand-700 ring-brand-100", INFO: "bg-brand-50 text-brand-700 ring-brand-100", MANUAL: "bg-brand-50 text-brand-700 ring-brand-100",
  DISCOVERED: "bg-muted-50 text-muted-600 ring-muted-100", IGNORED: "bg-ink-100 text-ink-500 ring-ink-200", DISABLED: "bg-ink-100 text-ink-500 ring-ink-200",
  NOT_REQUIRED: "bg-ink-100 text-ink-500 ring-ink-200",
};
const DOT: Record<string, string> = { HEALTHY: "bg-ok-500", UNHEALTHY: "bg-bad-500", UNKNOWN: "bg-ink-400", DISABLED: "bg-ink-300", PENDING_APPROVAL: "bg-warn-500" };

export function Badge({ value, label }: { value?: string | null; label?: string }) {
  if (!value) return <span className="muted">—</span>;
  const cls = STATUS_STYLES[value] || "bg-ink-100 text-ink-600 ring-ink-200";
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11.5px] font-medium ring-1 ring-inset ${cls}`}>
      {DOT[value] && <span className={`h-1.5 w-1.5 rounded-full ${DOT[value]}`} />}
      {label || value.replace(/_/g, " ")}
    </span>
  );
}

export function Spinner({ label }: { label?: string }) {
  return <div className="flex items-center gap-2 py-8 text-ink-500 justify-center"><Loader2 className="h-4 w-4 animate-spin" />{label || "Loading…"}</div>;
}

export function EmptyState({ title, hint, action }: { title: string; hint?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-10 text-center">
      <Inbox className="mb-2 h-6 w-6 text-ink-300" />
      <div className="font-medium text-ink-700">{title}</div>
      {hint && <div className="mt-1 max-w-md text-[12.5px] text-ink-500">{hint}</div>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-bad-100 bg-bad-50 px-4 py-3 text-bad-700">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="flex-1 text-[13px]">{message}</div>
      {onRetry && <button className="btn-secondary btn-sm" onClick={onRetry}><RefreshCw className="h-3.5 w-3.5" />Retry</button>}
    </div>
  );
}

export function Drawer({ open, onClose, title, subtitle, children, width = "max-w-3xl", footer }: {
  open: boolean; onClose: () => void; title: ReactNode; subtitle?: ReactNode; children: ReactNode; width?: string; footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  const titleId = useId();
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <div className="absolute inset-0 bg-ink-900/30" onClick={onClose} />
      <div className={`relative flex h-full w-full ${width} flex-col bg-white shadow-2xl`}>
        <div className="flex items-start justify-between gap-3 border-b border-ink-200 px-5 py-3">
          <div className="min-w-0"><h2 id={titleId} className="truncate text-[16px]">{title}</h2>{subtitle && <div className="mt-0.5 text-[12.5px] text-ink-500">{subtitle}</div>}</div>
          <button className="btn-ghost btn-sm" onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-ink-200 px-5 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Modal({ open, onClose, title, children, footer, wide }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  const titleId = useId();
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <div className="absolute inset-0 bg-ink-900/30" onClick={onClose} />
      <div className={`relative flex max-h-[90vh] w-full ${wide ? "max-w-3xl" : "max-w-lg"} flex-col rounded-xl bg-white shadow-2xl`}>
        <div className="flex items-center justify-between border-b border-ink-200 px-5 py-3">
          <h2 id={titleId}>{title}</h2>
          <button className="btn-ghost btn-sm" onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
        </div>
        <div className="overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-ink-200 px-5 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function ConfirmDialog({ open, title, message, confirmLabel = "Confirm", danger, busy, onConfirm, onCancel, requireText }: {
  open: boolean; title: string; message: ReactNode; confirmLabel?: string; danger?: boolean; busy?: boolean;
  onConfirm: () => void; onCancel: () => void; requireText?: string;
}) {
  const [typed, setTyped] = useState("");
  useEffect(() => { if (open) setTyped(""); }, [open]);
  return (
    <Modal open={open} onClose={onCancel} title={title} footer={<>
      <button className="btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
      <button className={danger ? "btn-danger" : "btn-primary"} onClick={onConfirm}
        disabled={busy || (!!requireText && typed !== requireText)}>{busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}{confirmLabel}</button>
    </>}>
      <div className="text-[13px] text-ink-700">{message}</div>
      {requireText && (
        <div className="mt-3">
          <label className="label">Type <span className="mono font-semibold text-ink-800">{requireText}</span> to confirm</label>
          <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus />
        </div>
      )}
    </Modal>
  );
}

export function Field({ label, hint, error, children, className = "" }: { label: string; hint?: ReactNode; error?: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <label className="label">{label}</label>
      {children}
      {error ? <div className="mt-1 text-[12px] text-bad-600">{error}</div> : hint ? <div className="mt-1 text-[11.5px] text-ink-400">{hint}</div> : null}
    </div>
  );
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label?: string; disabled?: boolean }) {
  return (
    <label className={`inline-flex items-center gap-2 ${disabled ? "opacity-50" : "cursor-pointer"}`}>
      <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={`relative h-5 w-9 rounded-full transition-colors ${checked ? "bg-brand-600" : "bg-ink-300"}`}>
        <span className={`absolute left-0 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-[18px]" : "translate-x-0.5"}`} />
      </button>
      {label && <span className="text-[13px] text-ink-700">{label}</span>}
    </label>
  );
}

export function KV({ items, cols = 2 }: { items: [string, ReactNode][]; cols?: 1 | 2 | 3 }) {
  const grid = { 1: "grid-cols-1", 2: "grid-cols-1 sm:grid-cols-2", 3: "grid-cols-1 sm:grid-cols-3" }[cols];
  return (
    <dl className={`grid ${grid} gap-x-6 gap-y-3`}>
      {items.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="kv-key">{k}</dt>
          <dd className="mt-0.5 break-words text-[13px] text-ink-800">{v === null || v === undefined || v === "" ? <span className="muted">unavailable</span> : v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function JsonView({ value, collapsed = false }: { value: unknown; collapsed?: boolean }) {
  return <div className="overflow-x-auto rounded-lg border border-ink-200 bg-ink-50 p-3 mono leading-5"><JsonNode v={value} depth={0} collapsed={collapsed} /></div>;
}

function JsonNode({ v, depth, collapsed, name }: { v: unknown; depth: number; collapsed: boolean; name?: string }) {
  const [open, setOpen] = useState(!collapsed || depth < 1);
  const keyEl = name !== undefined ? <span className="text-brand-700">"{name}"</span> : null;
  if (v !== null && typeof v === "object") {
    const entries = Array.isArray(v) ? v.map((x, i) => [String(i), x] as [string, unknown]) : Object.entries(v as Record<string, unknown>);
    const br = Array.isArray(v) ? ["[", "]"] : ["{", "}"];
    return (
      <div style={{ paddingLeft: depth ? 14 : 0 }}>
        <button className="inline-flex items-center text-ink-600 hover:text-ink-900" onClick={() => setOpen(!open)}>
          {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        </button>
        {keyEl}{keyEl && ": "}{br[0]}{!open && <span className="text-ink-400"> {entries.length} items {br[1]}</span>}
        {open && entries.map(([k, x]) => <JsonNode key={k} v={x} depth={depth + 1} collapsed={collapsed} name={Array.isArray(v) ? undefined : k} />)}
        {open && <div>{br[1]}</div>}
      </div>
    );
  }
  const cls = typeof v === "string" ? "text-ok-700" : typeof v === "number" ? "text-warn-700" : "text-muted-600";
  return <div style={{ paddingLeft: depth ? 14 : 0 }} className="break-all">{keyEl}{keyEl && ": "}<span className={cls}>{JSON.stringify(v)}</span></div>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="mb-4 flex gap-1 border-b border-ink-200">
      {tabs.map((t) => (
        <button key={t.id} onClick={() => onChange(t.id)}
          className={`-mb-px border-b-2 px-3 py-2 text-[13px] font-medium ${value === t.id ? "border-brand-600 text-brand-700" : "border-transparent text-ink-500 hover:text-ink-800"}`}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Reasons({ reasons }: { reasons: string[] }) {
  if (!reasons?.length) return <span className="muted">No reasons recorded</span>;
  return <ul className="list-disc space-y-1 pl-4 text-[12.5px] text-ink-700">{reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>;
}

export function Select({ value, onChange, options, placeholder, className = "" }: {
  value: string | number | undefined | null; onChange: (v: string) => void; options: { value: string | number; label: string }[]; placeholder?: string; className?: string;
}) {
  return (
    <select className={`input pr-7 ${className}`} value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}
