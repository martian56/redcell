import { useWorkspace, type PanelId, type TileId } from '@/store/workspace';

const GROUPS: Record<TileId, PanelId[]> = {
  'tile-agents': ['agents'],
  'tile-feed': ['feed'],
  'tile-findings': ['findings', 'context'],
  'tile-terminals': ['terminals', 'browser'],
  'tile-chat': ['chat', 'interceptions'],
  'tile-surface': ['surface', 'coverage', 'loot', 'listeners', 'proxy'],
};

const column = (top: TileId, bottom: TileId) => ({
  type: 'split' as const,
  direction: 'column' as const,
  children: [top, bottom],
  splitPercentages: [50, 50],
});

export function arrangeTiles() {
  const layout = {
    type: 'split' as const,
    direction: 'row' as const,
    children: [
      column('tile-agents', 'tile-feed'),
      {
        type: 'split' as const,
        direction: 'row' as const,
        children: [column('tile-findings', 'tile-terminals'), column('tile-chat', 'tile-surface')],
        splitPercentages: [50, 50],
      },
    ],
    splitPercentages: [22, 78],
  };
  const tiles = Object.fromEntries(
    Object.entries(GROUPS).map(([id, panels]) => [id, { panels: [...panels], active: panels[0]! }]),
  );
  useWorkspace.setState({ kind: 'network', tiles });
  useWorkspace.getState().setLayout(layout);
}
