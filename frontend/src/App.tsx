import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api, AUTH_REQUIRED, type AuthState } from "./api/client";
import Login from "./pages/Login";
import Logo from "./components/Logo";
import SysSession from "./components/SysSession";
import { InfoTip } from "./components/InfoTip";
import { FIELD_INFO } from "./fields";
import Account from "./pages/Account";
import Audit from "./pages/Audit";
import Check from "./pages/Check";
import Compare from "./pages/Compare";
import CreatePdbs from "./pages/CreatePdbs";
import DropPdbs from "./pages/DropPdbs";
import IncreaseSoe from "./pages/IncreaseSoe";
import LoadSoe from "./pages/LoadSoe";
import Dashboard from "./pages/Dashboard";
import Environment from "./pages/Environment";
import Placeholder from "./pages/Placeholder";
import Pdbs from "./pages/Pdbs";
import Profiles from "./pages/Profiles";
import RunDetail from "./pages/RunDetail";
import Runs from "./pages/Runs";
import Users from "./pages/Users";
import Workload from "./pages/Workload";

const NAV: { to: string; label: string; milestone?: string; also?: string[]; groupEnd?: boolean; admin?: boolean }[] = [
  { to: "/", label: "Dashboard" },
  { to: "/pdbs", label: "PDBs", also: ["/drop"], groupEnd: true },
  { to: "/create", label: "Create PDBs" },
  { to: "/load", label: "Load SOE" },
  { to: "/increase", label: "Increase SOE", groupEnd: true },
  { to: "/check", label: "Check connections" },
  { to: "/workload", label: "Run workload" },
  { to: "/runs", label: "Runs", groupEnd: true },
  { to: "/profiles", label: "Profiles" },
  { to: "/environment", label: "Environment" },
  { to: "/audit", label: "Audit log" },
  { to: "/users", label: "Users", admin: true },
];

type Theme = "auto" | "light" | "dark";

function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      return (localStorage.getItem("theme") as Theme) || "auto";
    } catch {
      return "auto";
    }
  });
  useEffect(() => {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("theme", theme);
    } catch {
      /* storage unavailable */
    }
  }, [theme]);
  return [theme, setTheme];
}

function ProfileSwitcher() {
  const qc = useQueryClient();
  const { data: profiles } = useQuery({ queryKey: ["profiles"], queryFn: api.profiles });
  const activate = useMutation({
    mutationFn: (id: number) => api.activateProfile(id),
    onSuccess: () => qc.invalidateQueries(),
  });
  const active = profiles?.find((p) => p.is_active);
  return (
    <span className="label-row">
    <label className="profile-switch">
      <span>Profile</span>
      <select value={active?.id ?? ""} onChange={(e) => activate.mutate(Number(e.target.value))} disabled={!profiles}>
        {profiles?.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
    <InfoTip text={FIELD_INFO.active_profile} label="Profile" />
    </span>
  );
}

function UserMenu({ user, role }: { user: string; role: string | null }) {
  const qc = useQueryClient();
  return (
    <span className="small user-menu">
      <span className="muted">Signed in as</span> <strong>{user}</strong>
      {role && <span className="muted"> ({role})</span>}{" "}
      <Link to="/account" className="small">Change password</Link>
      <span className="sep" aria-hidden="true">·</span>
      <button className="linkbtn small" onClick={async () => { await api.logout(); qc.clear(); window.location.reload(); }}>
        Sign out
      </button>
    </span>
  );
}

export default function App() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: api.authState, staleTime: Infinity });
  useEffect(() => {
    const onAuth = () => qc.invalidateQueries({ queryKey: ["auth"] });
    window.addEventListener(AUTH_REQUIRED, onAuth);
    return () => window.removeEventListener(AUTH_REQUIRED, onAuth);
  }, [qc]);
  if (auth.isLoading) return null;
  if (auth.data?.auth_enabled && !auth.data.user) {
    return <Login tls={auth.data.tls} onDone={() => { void qc.resetQueries(); }} />;
  }
  return <Shell auth={auth.data} />;
}

const THEME_NEXT: Record<Theme, Theme> = { auto: "light", light: "dark", dark: "auto" };
const THEME_LABEL: Record<Theme, string> = { auto: "Auto (follows the system)", light: "Light", dark: "Dark" };

function Shell({ auth }: { auth: AuthState | undefined }) {
  const user = auth?.auth_enabled ? auth.user : null;
  const isAdmin = !auth?.auth_enabled || auth.role === "admin";
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: api.health });
  const [theme, setTheme] = useTheme();
  const location = useLocation();
  return (
    <>
      <div className="app-head">
        <header className="top">
          <Link to="/" className="brand" style={{ color: "inherit", textDecoration: "none" }}>
            <Logo />
            <span className="name">Easy Oracle Workload Creation</span>
            <span className="sub">Swingbench SOE</span>
          </Link>
          {health?.mode === "simulate" && (
            <span className="badge badge-sim" title="Stub executables from tools/stubs are used instead of Oracle tools">
              Simulation
            </span>
          )}
          {health?.mode === "real" && <span className="badge badge-real">Live Oracle</span>}
          <span className="badge" title="Version">v{health?.version ?? "…"}</span>
          <div className="controls">
            <SysSession />
            <ProfileSwitcher />
            {user && <UserMenu user={user} role={auth?.role ?? null} />}
            <button className="icon-btn theme-switch" type="button" onClick={() => setTheme(THEME_NEXT[theme])}
              title={`Theme: ${THEME_LABEL[theme]}. Click for ${THEME_LABEL[THEME_NEXT[theme]]}.`}
              aria-label={`Theme: ${THEME_LABEL[theme]}`}>
              ◐{theme !== "auto" && <span className="small muted"> {theme}</span>}
            </button>
          </div>
        </header>
        <nav className="tabs" aria-label="Pages">
          {NAV.filter((n) => !n.admin || isAdmin).map((n) => (
            <span key={n.to} style={{ display: "contents" }}>
              <NavLink to={n.to} end={n.to === "/"}
                className={({ isActive }) => (isActive || n.also?.includes(location.pathname) ? "active" : "")}>
                {n.label}
                {n.milestone && <span className="tag" title={`Arrives in milestone ${n.milestone}`}> {n.milestone}</span>}
              </NavLink>
              {n.groupEnd && <span className="tab-sep" aria-hidden="true" />}
            </span>
          ))}
        </nav>
      </div>
      <main className="content">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/profiles" element={<Profiles />} />
          <Route path="/environment" element={<Environment />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/users" element={<Users auth={auth} />} />
          <Route path="/account" element={<Account auth={auth} />} />
          <Route path="/pdbs" element={<Pdbs />} />
          <Route path="/check" element={<Check />} />
          <Route path="/create" element={<CreatePdbs />} />
          <Route path="/drop" element={<DropPdbs />} />
          <Route path="/load" element={<LoadSoe />} />
          <Route path="/increase" element={<IncreaseSoe />} />
          <Route path="/workload" element={<Workload />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/compare" element={<Compare />} />
          <Route path="/runs/:id" element={<RunDetail key={location.pathname} />} />
          {NAV.filter((n) => n.milestone).map((n) => (
            <Route key={n.to} path={n.to} element={<Placeholder title={n.label} milestone={n.milestone!} />} />
          ))}
          <Route path="*" element={<Placeholder title="Not found" />} />
        </Routes>
      </main>
    </>
  );
}
