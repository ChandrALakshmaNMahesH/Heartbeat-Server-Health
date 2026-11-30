import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Activity, ArrowRight, BellRing, Eye, EyeOff, Gauge, Loader2, Lock, ShieldCheck, User } from "lucide-react";
import { RisingBars } from "@/components/premium/RisingBars";
import { lastSignedOutUser, useAuth } from "@/contexts/AuthContext";
import { errorMessage } from "@/api/client";

export default function LoginPage() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string } };
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const prev = lastSignedOutUser();
  const target = (who?: string) => (loc.state?.from && (!prev || prev === who) ? loc.state.from : "/");
  if (user) return <Navigate to={target(user.username)} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username.trim(), password);
      nav(target(username.trim()), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const input = "h-[52px] w-full rounded-xl border border-white/15 bg-white/[.03] pl-11 pr-3 text-[15px] text-white placeholder:text-white/40 transition focus:border-[#7b93ff] focus:bg-white/[.05] focus:outline-none focus:ring-4 focus:ring-[#7b93ff]/15";
  return (
    <div className="ma-login grid min-h-[100dvh] grid-cols-1 lg:h-[100dvh] lg:grid-cols-[1.05fr_1fr] lg:overflow-hidden" data-testid="login">
      <section className="ma-login-left relative flex flex-col overflow-hidden px-6 pb-6 pt-7 sm:px-12 lg:h-full lg:px-[clamp(40px,5vw,80px)] lg:pb-[3vh] lg:pt-[clamp(24px,6vh,64px)]">
        <div className="ma-login-grid" aria-hidden />
        <div className="pointer-events-none absolute -left-32 top-1/3 h-[420px] w-[420px] rounded-full bg-[#3ccf8e]/10 blur-3xl" aria-hidden />
        <div className="pointer-events-none absolute -right-24 -top-24 h-[380px] w-[380px] rounded-full bg-[#5b7cff]/15 blur-3xl" aria-hidden />
        <div className="relative z-10 flex items-center gap-3">
          <img src="/brand/modern-algos-mark.png" alt="" width={56} height={56} className="h-12 w-12 sm:h-14 sm:w-14" />
          <div className="leading-none">
            <div className="font-display text-[24px] font-extrabold tracking-tight sm:text-[27px]"><span className="text-[#41b649]">MODERN</span> <span className="text-[#1aa6a0]">ALGOS</span></div>
            <div className="mt-1 text-[11.5px] text-white/45">A <span className="font-semibold text-[#2f6bff]">Nvest</span> Group Company</div>
          </div>
        </div>
        <div className="relative z-10 mt-10 max-w-[580px] lg:my-auto">
          <div className="mb-4 flex items-center gap-2 text-[14px] text-white/60"><Lock className="h-4 w-4" />Secure monitoring sign-in</div>
          <h1 className="font-display text-[40px] font-extrabold leading-[1.06] tracking-tight text-white sm:text-[52px] lg:text-[clamp(36px,6.2vh,60px)]">Every Heartbeat.<br /><span className="text-[#7b93ff]">Every Server,</span><br />Every Customer.</h1>
          <p className="mt-[2.6vh] max-w-[520px] text-[16px] leading-relaxed text-white/65 lg:text-[clamp(15px,2vh,18px)]">Live heartbeat and server health for every Modern Algos customer, from the opening bell to the close — with alerts the moment something stops.</p>
          <ul className="mt-[3.4vh] grid max-w-[580px] grid-cols-1 gap-3 sm:grid-cols-3">
            {([[Activity, "Live heartbeats"], [Gauge, "Server health"], [BellRing, "Email alerts"]] as const).map(([Icon, t], i) => (
              <li key={t} className="ma-login-feat" style={{ animationDelay: `${0.5 + i * 0.12}s` }}>
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white/[.07] text-[#7fe0b0]"><Icon className="h-[18px] w-[18px]" /></span>
                <span className="text-[14px] font-semibold text-white">{t}</span>
              </li>
            ))}
          </ul>
        </div>
        <RisingBars className="pointer-events-none relative z-0 mt-6 h-[150px] w-auto shrink-0 self-start lg:-ml-2 lg:mt-0 lg:h-[clamp(100px,22vh,230px)]" />
      </section>
      <section className="ma-login-right relative flex flex-col items-center justify-center overflow-hidden border-white/10 px-6 py-10 lg:h-full lg:border-l">
        <div className="ma-login-rgrid" aria-hidden />
        <div className="pointer-events-none absolute left-1/2 top-1/2 h-[560px] w-[560px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[#5b7cff]/[.08] blur-3xl" aria-hidden />
        <form onSubmit={submit} className="ma-login-card relative z-10 w-full max-w-[480px]" aria-label="Sign in">
          <div className="mb-6 grid h-12 w-12 place-items-center rounded-2xl bg-white/[.06] ring-1 ring-white/10"><img src="/brand/modern-algos-mark.png" alt="" width={30} height={30} /></div>
          <h2 className="font-display text-[32px] font-extrabold tracking-tight text-white">Welcome back</h2>
          <p className="mt-1.5 text-[15.5px] text-white/65">Use the account your administrator created for you</p>
          {error && <div className="mt-6 rounded-xl border border-[#ff6b78]/30 bg-[#ff6b78]/10 px-4 py-3 text-[14px] text-[#ffb3ba]" role="alert">{error}</div>}
          <label htmlFor="u" className="mt-[clamp(20px,4vh,36px)] block text-[15px] font-semibold text-white/90">Username</label>
          <div className="relative mt-2">
            <User className="pointer-events-none absolute left-4 top-1/2 h-[18px] w-[18px] -translate-y-1/2 text-white/45" />
            <input id="u" className={input} placeholder="Enter your username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
          </div>
          <label htmlFor="p" className="mt-5 block text-[15px] font-semibold text-white/90">Password</label>
          <div className="relative mt-2">
            <Lock className="pointer-events-none absolute left-4 top-1/2 h-[18px] w-[18px] -translate-y-1/2 text-white/45" />
            <input id="p" type={show ? "text" : "password"} className={`${input} pr-12`} placeholder="Enter your password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            <button type="button" onClick={() => setShow(!show)} className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-white/50 hover:text-white" aria-label={show ? "Hide password" : "Show password"}>
              {show ? <EyeOff className="h-[18px] w-[18px]" /> : <Eye className="h-[18px] w-[18px]" />}
            </button>
          </div>
          <button className="ma-login-btn mt-[clamp(20px,3.6vh,32px)] flex h-[54px] w-full items-center justify-center gap-2 rounded-xl text-[16.5px] font-bold text-white focus:outline-none focus:ring-4 focus:ring-[#7b93ff]/30 disabled:cursor-not-allowed disabled:opacity-55" disabled={busy || !username || !password}>
            {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <>Continue <ArrowRight className="h-5 w-5" /></>}
          </button>
          <p className="mt-5 flex items-center justify-center gap-1.5 text-center text-[12.5px] text-white/45"><ShieldCheck className="h-4 w-4 shrink-0" />Access is restricted and logged. Accounts are created by your administrator.</p>
        </form>
        <p className="relative z-10 mt-6 text-[12px] text-white/30">© {new Date().getFullYear()} Modern Algos · A Nvest Group Company</p>
      </section>
    </div>
  );
}
