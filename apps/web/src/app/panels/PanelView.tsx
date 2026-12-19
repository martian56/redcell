import { lazy, Suspense } from 'react';
import type { PanelId } from '@/store/workspace';
import { AgentGraphPanel } from './AgentGraphPanel';
import { LiveFeedPanel } from './LiveFeedPanel';
import { FindingsPanel } from './FindingsPanel';
import { ContextPanel } from './ContextPanel';
import { ListenersPanel } from './ListenersPanel';
import { ProxyPanel } from './ProxyPanel';
import { ChatPanel } from './ChatPanel';
import { AttackSurfacePanel } from './AttackSurfacePanel';
import { LootPanel } from './LootPanel';
import { ReportsPanel } from './ReportsPanel';
import { FilesPanel } from './FilesPanel';
import { IntelPanel } from './IntelPanel';
import { CoveragePanel } from './CoveragePanel';
import { InterceptionPanel } from './InterceptionPanel';
import { PlanPanel } from './PlanPanel';
import { SessionSettingsPanel } from './SessionSettingsPanel';

const TerminalsPanel = lazy(() => import('./TerminalsPanel').then((m) => ({ default: m.TerminalsPanel })));
const BrowserPanel = lazy(() => import('./BrowserPanel').then((m) => ({ default: m.BrowserPanel })));
const DevicePanel = lazy(() => import('./DevicePanel').then((m) => ({ default: m.DevicePanel })));

function render(id: PanelId) {
  switch (id) {
    case 'agents':
      return <AgentGraphPanel />;
    case 'feed':
      return <LiveFeedPanel />;
    case 'findings':
      return <FindingsPanel />;
    case 'terminals':
      return <TerminalsPanel />;
    case 'context':
      return <ContextPanel />;
    case 'listeners':
      return <ListenersPanel />;
    case 'proxy':
      return <ProxyPanel />;
    case 'chat':
      return <ChatPanel />;
    case 'surface':
      return <AttackSurfacePanel />;
    case 'loot':
      return <LootPanel />;
    case 'reports':
      return <ReportsPanel />;
    case 'browser':
      return <BrowserPanel />;
    case 'device':
      return <DevicePanel />;
    case 'files':
      return <FilesPanel />;
    case 'intel':
      return <IntelPanel />;
    case 'coverage':
      return <CoveragePanel />;
    case 'interceptions':
      return <InterceptionPanel />;
    case 'plan':
      return <PlanPanel />;
    case 'settings':
      return <SessionSettingsPanel />;
    default:
      return null;
  }
}

export function PanelView({ id }: { id: PanelId }) {
  return <Suspense fallback={<div className="route-loading" />}>{render(id)}</Suspense>;
}
