import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "@/contexts/AuthContext";
import { PremiumLayout } from "@/layouts/PremiumLayout";
import { Spinner } from "@/components/ui";
import LoginPage from "@/pages/LoginPage";

const AllBrokers = lazy(() => import("@/pages/AllBrokersPage"));
const Home = lazy(() => import("@/pages/premium/HomePage"));
const BrokerHome = lazy(() => import("@/pages/premium/BrokerHomePage"));
const BrokerDashboard = lazy(() => import("@/pages/BrokerDashboardPage"));
const Requests = lazy(() => import("@/pages/premium/RequestsPage"));
const UsersAccess = lazy(() => import("@/pages/premium/UsersAccessPage"));
const SimpleSettings = lazy(() => import("@/pages/premium/SimpleSettingsPage"));
const AppHistory = lazy(() => import("@/pages/premium/AppHistoryPage"));
const ServerHealth = lazy(() => import("@/pages/premium/ServerHealthPage"));
const OverviewServers = lazy(() => import("@/pages/premium/OverviewServerHealthPage"));
const ServerSetup = lazy(() => import("@/pages/premium/ServerSetupPage"));
const Clients = lazy(() => import("@/pages/premium/ClientsPage"));
const Versions = lazy(() => import("@/pages/premium/VersionsPage"));
const ReportsAlerts = lazy(() => import("@/pages/premium/ReportsAlertsPage"));

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <Spinner label="Checking session…" />;
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />;
  return <>{children}</>;
}

function Perm({ p, children }: { p: string; children: ReactNode }) {
  const { can } = useAuth();
  if (!can(p)) return <Navigate to="/" replace />;
  return <>{children}</>;
}

export function AppRoutes() {
  return (
    <Suspense fallback={<Spinner />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth><PremiumLayout /></RequireAuth>}>
          <Route index element={<Home />} />
          <Route path="heartbeat" element={<AllBrokers />} />
          <Route path="broker/:code" element={<BrokerHome />} />
          <Route path="broker/:code/heartbeat" element={<BrokerDashboard />} />
          <Route path="broker/:code/app/:id" element={<AppHistory />} />
          <Route path="broker/:code/servers" element={<ServerHealth />} />
          <Route path="servers" element={<OverviewServers />} />
          <Route path="broker/:code/clients" element={<Clients />} />
          <Route path="versions" element={<Versions />} />
          <Route path="reports" element={<ReportsAlerts />} />
          <Route path="requests" element={<Requests />} />
          <Route path="servers/setup" element={<Perm p="settings.manage"><ServerSetup /></Perm>} />
          <Route path="users" element={<Perm p="users.manage"><UsersAccess /></Perm>} />
          <Route path="settings" element={<SimpleSettings />} />
          {/* Everything else (discovery, investigation, incidents) runs internally; old links go home. */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
