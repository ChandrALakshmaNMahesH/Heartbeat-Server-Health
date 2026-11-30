import { useRef, useState, type ClipboardEvent, type KeyboardEvent } from "react";
import { X } from "lucide-react";

const RX = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;
/** Pulls addresses out of "Name <a@b.com>, c@d.com; e@f.com" (what Outlook / Gmail copy). */
export function parseEmails(text: string) {
  const found = text.replace(/mailto:/gi, "").match(/[^\s,;<>"'()]+@[^\s,;<>"'()]+/g);
  if (found) return found;                 // names around addresses ("Rahul <rahul@x.com>") are dropped
  return text.split(/[,;\n\t ]+/).map((x) => x.trim()).filter(Boolean);
}

/** Gmail-style address field: type and press Enter, comma or space; paste a whole list; Backspace removes the last;
 *  click × to remove one. Wrong addresses stay as red chips so they can be fixed. */
export function EmailChips({ value, onChange, label, placeholder, testid }: {
  value: string[]; onChange: (v: string[]) => void; label: string; placeholder?: string; testid?: string }) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  const add = (raw: string) => {
    const got = parseEmails(raw);
    if (!got.length) return;
    const seen = new Set(value.map((x) => x.toLowerCase()));
    onChange([...value, ...got.filter((x) => { const k = x.toLowerCase(); if (seen.has(k)) return false; seen.add(k); return true; })]);
    setText("");
  };
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    if (["Enter", ",", ";", " ", "Tab"].includes(e.key) && text.trim()) { e.preventDefault(); add(text); }
    else if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
  };
  const paste = (e: ClipboardEvent<HTMLInputElement>) => { const t = e.clipboardData.getData("text"); if (/[,;\s]/.test(t.trim())) { e.preventDefault(); add(t); } };
  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-[12.5px] font-semibold text-pm-muted"><span>{label}</span>{value.length > 0 && <span className="font-normal">{value.length} address{value.length > 1 ? "es" : ""}</span>}</div>
      <div className="flex min-h-[46px] cursor-text flex-wrap items-center gap-1.5 rounded-xl border border-pm-border bg-pm-surface2 px-2 py-1.5 focus-within:border-pm-accent focus-within:ring-2 focus-within:ring-pm-accentbg"
        onClick={() => ref.current?.focus()} data-testid={testid}>
        {value.map((e, i) => {
          const ok = RX.test(e);
          return (
            <span key={e + i} className={`inline-flex max-w-full items-center gap-1 rounded-full py-1 pl-2.5 pr-1 text-[13px] font-medium ${ok ? "bg-pm-surface text-pm-text ring-1 ring-pm-border" : "bg-pm-badbg text-pm-bad ring-1 ring-pm-bad/40"}`} title={ok ? e : "Not a valid email address"}>
              <span className={`grid h-5 w-5 shrink-0 place-items-center rounded-full text-[10.5px] font-bold uppercase ${ok ? "bg-pm-accentbg text-pm-accent" : "bg-pm-bad text-white"}`}>{e[0]}</span>
              <span className="truncate">{e}</span>
              <button type="button" onClick={(ev) => { ev.stopPropagation(); onChange(value.filter((_, j) => j !== i)); }} aria-label={`Remove ${e}`} className="grid h-5 w-5 place-items-center rounded-full text-pm-muted hover:bg-pm-surface2 hover:text-pm-text"><X className="h-3.5 w-3.5" /></button>
            </span>
          );
        })}
        <input ref={ref} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} onPaste={paste} onBlur={() => text.trim() && add(text)}
          placeholder={value.length ? "" : placeholder} aria-label={label} className="min-w-[180px] flex-1 bg-transparent px-1 py-1 text-[14px] text-pm-text outline-none placeholder:text-pm-muted" />
      </div>
    </div>
  );
}
