import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useMatch } from 'react-router-dom';
import { AuthGate } from '@/app/AuthGate';
import { DashboardShell } from '@/app/DashboardShell';
import { Toaster } from '@/components/ui/toast';
import { LiveNotifier } from '@/app/LiveNotifier';
import { TooltipLayer } from '@/components/ui/Tooltip';
import { PANEL_WINDOW_ROUTE } from '@/store/workspace';

const ConsolePage = lazy(() => import('@/app/ConsolePage').then((m) => ({ default: m.ConsolePage })));
const PanelWindowPage = lazy(() => import('@/app/PanelWindowPage').then((m) => ({ default: m.PanelWindowPage })));
const OverviewPage = lazy(() => import('@/app/pages/OverviewPage').then((m) => ({ default: m.OverviewPage })));
const SessionsPage = lazy(() => import('@/app/pages/SessionsPage').then((m) => ({ default: m.SessionsPage })));
const StartPage = lazy(() => import('@/app/pages/StartPage').then((m) => ({ default: m.StartPage })));
const FindingsPage = lazy(() => import('@/app/pages/FindingsPage').then((m) => ({ default: m.FindingsPage })));
const ReportsPage = lazy(() => import('@/app/pages/ReportsPage').then((m) => ({ default: m.ReportsPage })));
const ServersPage = lazy(() => import('@/app/pages/ServersPage').then((m) => ({ default: m.ServersPage })));
const ServerDetailPage = lazy(() => import('@/app/pages/ServerDetailPage').then((m) => ({ default: m.ServerDetailPage })));
const ProxiesPage = lazy(() => import('@/app/pages/ProxiesPage').then((m) => ({ default: m.ProxiesPage })));
const ProxyDetailPage = lazy(() => import('@/app/pages/ProxyDetailPage').then((m) => ({ default: m.ProxyDetailPage })));
const VpnPage = lazy(() => import('@/app/pages/VpnPage').then((m) => ({ default: m.VpnPage })));
const VpnDetailPage = lazy(() => import('@/app/pages/VpnDetailPage').then((m) => ({ default: m.VpnDetailPage })));
const SettingsPage = lazy(() => import('@/app/pages/SettingsPage').then((m) => ({ default: m.SettingsPage })));
const UpdatesPage = lazy(() => import('@/app/pages/UpdatesPage').then((m) => ({ default: m.UpdatesPage })));
const NotificationsPage = lazy(() => import('@/app/pages/NotificationsPage').then((m) => ({ default: m.NotificationsPage })));
const PlaybooksPage = lazy(() => import('@/app/pages/PlaybooksPage').then((m) => ({ default: m.PlaybooksPage })));
const KnowledgePage = lazy(() => import('@/app/pages/KnowledgePage').then((m) => ({ default: m.KnowledgePage })));

function ConsoleNotifier() {
  const inPanelWindow = useMatch(PANEL_WINDOW_ROUTE);
  return inPanelWindow ? null : <LiveNotifier />;
}

export function App() {
  return (
    <BrowserRouter>
      <AuthGate>
        <ConsoleNotifier />
        <Routes>
          <Route
            path={PANEL_WINDOW_ROUTE}
            element={
              <Suspense fallback={<div className="route-loading" />}>
                <PanelWindowPage />
              </Suspense>
            }
          />
          <Route element={<DashboardShell />}>
            <Route path="/overview" element={<OverviewPage />} />
            <Route path="/sessions" element={<SessionsPage />} />
            <Route path="/new" element={<StartPage />} />
            <Route path="/sessions/new" element={<Navigate to="/new" replace />} />
            <Route path="/sessions/:id" element={<ConsolePage />} />
            <Route path="/findings" element={<FindingsPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="/servers" element={<ServersPage />} />
            <Route path="/servers/:id" element={<ServerDetailPage />} />
            <Route path="/proxies" element={<ProxiesPage />} />
            <Route path="/proxies/:id" element={<ProxyDetailPage />} />
            <Route path="/vpn" element={<VpnPage />} />
            <Route path="/vpn/:id" element={<VpnDetailPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/knowledge" element={<KnowledgePage />} />
            <Route path="/playbooks" element={<PlaybooksPage />} />
            <Route path="/notifications" element={<NotificationsPage />} />
            <Route path="/updates" element={<UpdatesPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/overview" replace />} />
        </Routes>
      </AuthGate>
      <Toaster />
      <TooltipLayer />
    </BrowserRouter>
  );
}
