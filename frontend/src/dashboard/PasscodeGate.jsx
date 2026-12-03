import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router";
import { IconLock, PlanMark } from "../components/icons";
import { dashboardAccess, lockDashboard, onDashboardLocked, signIn } from "../lib/api";

const SLOW_MS = 4000; // a server on a free plan may have to wake up first

const toolLink = ({ isActive }) =>
  `whitespace-nowrap rounded-full px-2.5 py-1.5 transition-colors sm:px-3.5 ${isActive ? "bg-white/[0.12] text-white" : "text-white/70 hover:text-white"}`;

// The sales team's header, shared by the dashboard, the homes and the analytics. `children` sits at the right (the live status).
export function SalesHeader({ title, children }) {
  return (
    <header data-tone="dark" className="bg-night text-white">
      <div className="mx-auto flex max-w-[1376px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <Link to="/" className="flex items-center gap-2.5">
          <PlanMark />
          <span className="text-lg font-semibold tracking-[-0.02em]">LeadOps</span>
          <span className="text-white/60">{title}</span>
        </Link>
        <nav aria-label="Sales tools" className="order-last flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] p-1 text-sm lg:order-none">
          <NavLink to="/dashboard" end className={toolLink}>
            Dashboard
          </NavLink>
          <NavLink to="/dashboard/homes" className={toolLink}>
            Homes
          </NavLink>
          <NavLink to="/dashboard/analytics" className={toolLink}>
            Analytics
          </NavLink>
          <NavLink to="/demo" className={toolLink}>
            Demo site
          </NavLink>
        </nav>
        <div className="flex items-center gap-4">
          {children}
          <button
            type="button"
            onClick={lockDashboard}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3.5 py-1.5 text-sm hover:bg-white/10"
          >
            <IconLock className="size-4" />
            Lock
          </button>
        </div>
      </div>
    </header>
  );
}

function Shell({ children }) {
  return (
    <main className="hero-glow relative flex min-h-dvh items-center justify-center px-4">
      <div className="drafting-grid pointer-events-none absolute inset-0" aria-hidden="true" />
      <div className="relative flex w-full max-w-sm flex-col gap-4 rounded-[22px] bg-white p-7">
        <p className="flex items-center gap-2.5">
          <PlanMark />
          <span className="text-lg font-semibold tracking-[-0.02em]">LeadOps</span>
        </p>
        <h1 className="text-2xl font-medium tracking-[-0.03em]">Sales dashboard</h1>
        {children}
      </div>
    </main>
  );
}

const mainButton = "rounded-full bg-marigold px-5 py-3 font-medium text-night hover:bg-marigold-deep disabled:opacity-60";

// Nothing of the dashboard loads or shows before the API has accepted the passcode.
function PasscodeForm({ onOpen }) {
  const [code, setCode] = useState("");
  const [shown, setShown] = useState(false);
  const [checking, setChecking] = useState(false);
  const [slow, setSlow] = useState(false);
  const [problem, setProblem] = useState(null);

  async function open(event) {
    event.preventDefault();
    setChecking(true);
    setProblem(null);
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    try {
      await signIn(code.trim());
      onOpen();
      return;
    } catch (error) {
      setProblem(error.status || !(error instanceof TypeError) ? error.message : "The LeadOps server can't be reached. Check your connection and try again.");
    } finally {
      clearTimeout(timer);
    }
    setSlow(false);
    setChecking(false);
  }

  return (
    <Shell>
      <p className="text-sm text-muted">This page shows buyers&apos; names and phone numbers, so it needs the team&apos;s passcode.</p>
      <form onSubmit={open} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="dashboard-passcode" className="text-sm font-medium text-ink-soft">
            Passcode
          </label>
          <div className="relative">
            <input
              id="dashboard-passcode"
              required
              autoFocus
              maxLength={200}
              type={shown ? "text" : "password"}
              autoComplete="current-password"
              autoCapitalize="none"
              spellCheck={false}
              value={code}
              onChange={(event) => setCode(event.target.value)}
              className="w-full rounded-[12px] border border-line py-2.5 pl-3.5 pr-16 text-base text-ink focus:border-blueprint"
            />
            <button
              type="button"
              aria-pressed={shown}
              onClick={() => setShown((current) => !current)}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full px-2.5 py-1 text-xs font-medium text-blueprint hover:bg-concrete"
            >
              {shown ? "Hide" : "Show"}
            </button>
          </div>
        </div>
        {problem && (
          <p role="alert" className="text-sm font-medium text-alert">
            {problem}
          </p>
        )}
        <button type="submit" disabled={checking} className={mainButton}>
          {checking ? "Checking..." : "Open the dashboard"}
        </button>
        <p role="status" className="text-xs text-muted empty:hidden">
          {slow ? "Waking the server. This can take up to a minute." : ""}
        </p>
      </form>
    </Shell>
  );
}

// Everything the sales team sees goes through here.
export default function PasscodeGate({ children }) {
  const [access, setAccess] = useState("checking"); // checking | open | locked | offline

  useEffect(() => {
    let cancelled = false;
    dashboardAccess().then((answer) => !cancelled && setAccess(answer));
    const stop = onDashboardLocked(() => setAccess("locked"));
    return () => {
      cancelled = true;
      stop();
    };
  }, []);

  function retry() {
    setAccess("checking");
    dashboardAccess().then(setAccess);
  }

  if (access === "open") return children;
  if (access === "locked") return <PasscodeForm onOpen={() => setAccess("open")} />;
  if (access === "offline") {
    return (
      <Shell>
        <p role="alert" className="text-sm text-ink-soft">
          The LeadOps server can&apos;t be reached, so the dashboard stays locked. A server on a free plan may need up to a minute to wake up.
        </p>
        <button type="button" onClick={retry} className={mainButton}>
          Try again
        </button>
      </Shell>
    );
  }
  return <p className="p-8 text-sm text-muted">Opening the dashboard...</p>;
}
