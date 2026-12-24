import type { ReactNode } from 'react';

export type IconName =
  | 'overview'
  | 'sessions'
  | 'findings'
  | 'reports'
  | 'knowledge'
  | 'playbooks'
  | 'servers'
  | 'server'
  | 'proxies'
  | 'proxy'
  | 'vpn'
  | 'settings'
  | 'updates'
  | 'more'
  | 'agents'
  | 'terminals'
  | 'listeners'
  | 'surface'
  | 'loot'
  | 'engagements'
  | 'memory'
  | 'search'
  | 'bell'
  | 'user'
  | 'logout'
  | 'sidebar'
  | 'sidebarRight'
  | 'theme'
  | 'filter'
  | 'alert'
  | 'copy'
  | 'upload'
  | 'file'
  | 'arrowUp'
  | 'plus'
  | 'minus'
  | 'close'
  | 'maximize'
  | 'restore'
  | 'popout'
  | 'check'
  | 'chevronUp'
  | 'chevronDown'
  | 'chevronLeft'
  | 'chevronRight'
  | 'pause'
  | 'play'
  | 'stop'
  | 'steer'
  | 'dot'
  | 'square'
  | 'mic'
  | 'image'
  | 'speaker'
  | 'download';

function Cell({ x, y, w = 4, h = w }: { x: number; y: number; w?: number; h?: number }) {
  return (
    <rect
      className="rc-cell"
      x={x}
      y={y}
      width={w}
      height={h}
      rx="0.6"
      fill="currentColor"
      stroke="none"
    />
  );
}

const rack = (
  <>
    <path d="M3.5 4.5h17v6h-17zM3.5 13.5h17v6h-17z" />
    <Cell x={6} y={6.25} w={2.5} />
    <path d="M6.5 16.5h2" />
  </>
);

const relay = (
  <>
    <path d="M3 12h5.5M15.5 12H20M17 8.5l3.5 3.5-3.5 3.5" />
    <Cell x={10} y={10} />
  </>
);

const paths: Record<IconName, ReactNode> = {
  overview: (
    <>
      <path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4z" />
      <Cell x={13.2} y={13.2} w={7.6} />
    </>
  ),
  sessions: (
    <>
      <Cell x={3.5} y={4.5} />
      <path d="M11 6.5h9.5M3.5 12.5h17M3.5 18h11" />
    </>
  ),
  findings: (
    <>
      <path d="M12 3.5l7.5 3V12c0 4-3 7-7.5 8.5C7.5 19 4.5 16 4.5 12V6.5z" />
      <Cell x={10} y={9.5} />
    </>
  ),
  reports: (
    <>
      <path d="M6 3.5h8.5L19 8v12.5H6zM14.5 3.5V8H19" />
      <Cell x={9} y={12.5} />
    </>
  ),
  knowledge: (
    <>
      <path d="M5 17.5V6.5a2 2 0 012-2h12v15H7a2 2 0 01-2-2zm0 0a2 2 0 012-2h12" />
      <Cell x={9} y={7.5} />
    </>
  ),
  playbooks: (
    <>
      <path d="M5.5 3.5h13v17h-13zM11 8.5h4.5M11 12.5h4.5M8.5 16.5h7" />
      <Cell x={8} y={7.5} w={2} />
      <Cell x={8} y={11.5} w={2} />
    </>
  ),
  servers: rack,
  server: rack,
  proxies: relay,
  proxy: relay,
  vpn: (
    <>
      <path d="M3.5 20.5V11a8.5 8.5 0 0117 0v9.5M2 20.5h20" />
      <Cell x={10} y={13} />
    </>
  ),
  settings: (
    <>
      <path d="M3.5 7.5h9M19.5 7.5h1M3.5 16.5h1M11.5 16.5h9M6 14.5h4v4H6z" />
      <Cell x={14} y={5.5} />
    </>
  ),
  updates: (
    <>
      <path d="M19.5 12a7.5 7.5 0 11-2.2-5.3M19.5 3.5v3.7h-3.7" />
      <Cell x={10} y={10} />
    </>
  ),
  more: (
    <>
      <Cell x={3.5} y={10.5} w={3} />
      <Cell x={10.5} y={10.5} w={3} />
      <Cell x={17.5} y={10.5} w={3} />
    </>
  ),
  agents: (
    <>
      <Cell x={3} y={10} />
      <path d="M16 4.5h4v4h-4zM16 15.5h4v4h-4zM7.5 11.2L16 7M7.5 12.8L16 17" />
    </>
  ),
  terminals: (
    <>
      <path d="M3.5 4.5h17v15h-17zM7 9.5l3 2.5-3 2.5" />
      <Cell x={12.5} y={13.2} w={4.5} h={2.2} />
    </>
  ),
  listeners: (
    <>
      <Cell x={10} y={10} />
      <path d="M6.8 7a7.5 7.5 0 000 10M17.2 7a7.5 7.5 0 010 10M3.6 4.5a12 12 0 000 15M20.4 4.5a12 12 0 010 15" />
    </>
  ),
  surface: (
    <>
      <circle cx="12" cy="12" r="7.5" />
      <path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4" />
      <Cell x={10} y={10} />
    </>
  ),
  loot: (
    <>
      <path d="M3.5 3.5h8v8h-8zM11.5 11.5l8.5 8.5M15.5 15.5l2.5-2.5M18.2 18.2l2-2" />
      <Cell x={6} y={6} w={3} />
    </>
  ),
  engagements: (
    <>
      <path d="M12 3.5L20.5 8 12 12.5 3.5 8zM3.5 12.5L12 17l8.5-4.5M3.5 16.5L12 21l8.5-4.5" />
    </>
  ),
  memory: (
    <>
      <path d="M7 7h10v10H7zM10 3.5V7M14 3.5V7M10 17v3.5M14 17v3.5M3.5 10H7M3.5 14H7M17 10h3.5M17 14h3.5" />
      <Cell x={10} y={10} />
    </>
  ),
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6" />
      <path d="M15 15l5 5" />
    </>
  ),
  bell: (
    <>
      <path d="M6.5 15.5v-5a5.5 5.5 0 0111 0v5l1.5 2h-14z" />
      <Cell x={10.2} y={19} w={3.6} h={2.2} />
    </>
  ),
  user: (
    <>
      <circle cx="12" cy="8.5" r="3.5" />
      <path d="M5 20c0-3.6 3-6 7-6s7 2.4 7 6" />
    </>
  ),
  logout: <path d="M10 4.5H5.5v15H10M10 12h10M16.5 8.5L20 12l-3.5 3.5" />,
  sidebar: (
    <>
      <path d="M3.5 4.5h17v15h-17z" />
      <Cell x={5.6} y={6.6} w={3.2} h={10.8} />
    </>
  ),
  sidebarRight: (
    <>
      <path d="M3.5 4.5h17v15h-17z" />
      <Cell x={15.2} y={6.6} w={3.2} h={10.8} />
    </>
  ),
  theme: (
    <>
      <circle cx="12" cy="12" r="7.5" />
      <path d="M12 4.5a7.5 7.5 0 010 15z" fill="currentColor" stroke="none" />
    </>
  ),
  filter: <path d="M4 6.5h16M7 12h10M10 17.5h4" />,
  alert: (
    <>
      <path d="M12 4l9 15.5H3zM12 10v4" />
      <Cell x={11.1} y={15.6} w={1.8} />
    </>
  ),
  copy: <path d="M9 9h10.5v10.5H9zM6 15H4.5V4.5H15V6" />,
  upload: <path d="M12 15V4.5M7.5 9L12 4.5 16.5 9M4.5 15.5v4h15v-4" />,
  file: <path d="M6 3.5h8.5L19 8v12.5H6zM14.5 3.5V8H19" />,
  arrowUp: <path d="M12 19.5V5M6 11l6-6 6 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  minus: <path d="M5 12h14" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  maximize: <path d="M4.5 9.5v-5h5M14.5 4.5h5v5M19.5 14.5v5h-5M9.5 19.5h-5v-5" />,
  restore: <path d="M4.5 9.5h5v-5M14.5 4.5v5h5M19.5 14.5h-5v5M9.5 19.5v-5h-5" />,
  popout: <path d="M10.5 4.5h-6v15h15v-6M13.5 4.5h6v6M19.5 4.5L11 13" />,
  check: <path d="M5 12.5l4.5 4.5L19 7" />,
  chevronUp: <path d="M6 15l6-6 6 6" />,
  chevronDown: <path d="M6 9l6 6 6-6" />,
  chevronLeft: <path d="M15 6l-6 6 6 6" />,
  chevronRight: <path d="M9 6l6 6-6 6" />,
  pause: (
    <>
      <Cell x={6} y={5} w={4} h={14} />
      <Cell x={14} y={5} w={4} h={14} />
    </>
  ),
  play: <path d="M8 5.5v13l10-6.5z" strokeLinejoin="round" />,
  stop: <Cell x={6} y={6} w={12} />,
  steer: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M15.5 8.5l-2 5-5 2 2-5z" fill="currentColor" stroke="none" />
    </>
  ),
  dot: <Cell x={8} y={8} w={8} />,
  square: <path d="M8 8h8v8H8z" />,
  mic: (
    <>
      <path d="M9 3.5h6v10H9zM5.5 11.5a6.5 6.5 0 0013 0M12 18v3M8.5 21h7" />
      <Cell x={11} y={6.5} w={2} />
    </>
  ),
  image: (
    <>
      <path d="M3.5 4.5h17v15h-17zM3.5 16.5l5-5 4 4 2.5-2.5 5.5 5.5" />
      <Cell x={14.5} y={7.5} w={3} />
    </>
  ),
  speaker: (
    <>
      <path d="M4 9h4l5-4.5v15L8 15H4zM16.5 9a4.5 4.5 0 010 6M19 6.5a8 8 0 010 11" />
    </>
  ),
  download: <path d="M12 4.5V15M7.5 10.5L12 15l4.5-4.5M4.5 15.5v4h15v-4" />,
};

export function Icon({
  name,
  size = 16,
  strokeWidth = 1.6,
  className,
}: {
  name: IconName;
  size?: number;
  strokeWidth?: number;
  className?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="square"
      strokeLinejoin="miter"
      className={className}
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
