import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type ThemePref = "light" | "dark" | "system";
const KEY = "ma_theme";
const Ctx = createContext<{ pref: ThemePref; theme: "light" | "dark"; setPref: (p: ThemePref) => void; toggle: () => void } | null>(null);

const systemTheme = (): "light" | "dark" =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";

/** Theme preference: system by default, persisted per browser, applied to <html data-theme>. */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<ThemePref>(() => {
    try { return (localStorage.getItem(KEY) as ThemePref) || "system"; } catch { return "system"; }
  });
  const [sys, setSys] = useState(systemTheme());
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const h = () => setSys(systemTheme());
    mq?.addEventListener?.("change", h);
    return () => mq?.removeEventListener?.("change", h);
  }, []);
  const theme = pref === "system" ? sys : pref;
  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);
  const setPref = useCallback((p: ThemePref) => {
    setPrefState(p);
    try { localStorage.setItem(KEY, p); } catch { /* storage unavailable */ }
  }, []);
  const toggle = useCallback(() => setPref(theme === "dark" ? "light" : "dark"), [theme, setPref]);
  return <Ctx.Provider value={{ pref, theme, setPref, toggle }}>{children}</Ctx.Provider>;
}

export function useTheme() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useTheme outside ThemeProvider");
  return v;
}
