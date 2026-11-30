/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  // dark: follows the theme switch in the app (data-theme on <html>), not only the system setting
  darkMode: ["selector", '[data-theme="dark"]'],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
        display: ["Bricolage Grotesque Variable", "Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      colors: {
        pm: {
          bg: "var(--pm-bg)", surface: "var(--pm-surface)", surface2: "var(--pm-surface2)", border: "var(--pm-border)",
          text: "var(--pm-text)", muted: "var(--pm-muted)", accent: "var(--pm-accent)", accentbg: "var(--pm-accent-bg)",
          ok: "var(--pm-ok)", okbg: "var(--pm-ok-bg)", okbtn: "var(--pm-ok-btn)", bad: "var(--pm-bad)", badbg: "var(--pm-bad-bg)",
          badbtn: "var(--pm-bad-btn)", unk: "var(--pm-unk)", unkbg: "var(--pm-unk-bg)", side: "var(--pm-side)",
        },
        ink: { 50: "#f7f8fa", 100: "#eef0f4", 200: "#dde1e8", 300: "#c3c9d4", 400: "#8f98a8", 500: "#677184", 600: "#4b5466", 700: "#363e4e", 800: "#232936", 900: "#151a24" },
        brand: { 50: "#eef4ff", 100: "#dbe7fe", 200: "#bfd4fd", 300: "#93b6fb", 400: "#6191f6", 500: "#3d6ef0", 600: "#2a53d9", 700: "#2343b0", 800: "#22398c", 900: "#1f3370" },
        ok: { 50: "#ecfbf3", 100: "#d2f5e2", 500: "#1f9d61", 600: "#16804e", 700: "#12663f" },
        bad: { 50: "#fdf0f0", 100: "#fbdcdc", 500: "#d64545", 600: "#b83232", 700: "#972a2a" },
        warn: { 50: "#fff8eb", 100: "#feedc7", 500: "#d98a0b", 600: "#b46e06", 700: "#8f5609" },
        muted: { 50: "#f4f3fb", 100: "#e8e6f6", 500: "#6e66b3", 600: "#5a5299" },
      },
      boxShadow: {
        pm: "var(--pm-shadow)", card: "0 1px 2px rgba(21,26,36,0.04), 0 1px 3px rgba(21,26,36,0.06)" },
    },
  },
  plugins: [],
};
