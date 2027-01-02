import { useEffect, useState } from 'react';
import { pickThinkingVariant, type ThinkingVariant } from './thinkingVariants';

const FRAME = 'M20,3 H3 V29 H29 V12';
const CELL = { x: 11, y: 11, width: 10, height: 10 };
const SVG = { viewBox: '0 0 32 32', 'aria-hidden': true, focusable: false } as const;

let lastVariant: ThinkingVariant | null = null;

function MarkArt({ variant }: { variant: ThinkingVariant }) {
  switch (variant) {
    case 'draw':
      return (
        <svg {...SVG}>
          <path className="thinking-mark-frame thinking-mark-dim" pathLength={100} d={FRAME} />
          <path className="thinking-mark-frame thinking-mark-move" pathLength={100} d={FRAME} />
          <rect className="thinking-mark-cell" {...CELL} />
        </svg>
      );
    case 'patrol':
      return (
        <svg {...SVG}>
          <path className="thinking-mark-frame" d={FRAME} />
          <rect className="thinking-mark-cell thinking-mark-move" {...CELL} />
        </svg>
      );
    case 'breathe':
      return (
        <svg {...SVG}>
          <g className="thinking-mark-move">
            <path className="thinking-mark-frame" d={FRAME} />
            <rect className="thinking-mark-cell" {...CELL} />
          </g>
        </svg>
      );
    case 'turn':
      return (
        <svg {...SVG}>
          <path className="thinking-mark-frame thinking-mark-move" d={FRAME} />
          <rect className="thinking-mark-cell" {...CELL} />
        </svg>
      );
    case 'scan':
      return (
        <>
          {['thinking-mark-dim', 'thinking-mark-move'].map((layer) => (
            <svg key={layer} className={layer} {...SVG}>
              <path className="thinking-mark-frame" d={FRAME} />
              <rect className="thinking-mark-cell" {...CELL} />
            </svg>
          ))}
        </>
      );
    case 'lock':
      return (
        <svg {...SVG}>
          <path className="thinking-mark-frame thinking-mark-upper" d="M20,3 H3 V29" />
          <path className="thinking-mark-frame thinking-mark-lower" d="M3,29 H29 V12" />
          <rect className="thinking-mark-cell" {...CELL} />
        </svg>
      );
  }
}

export function Thinking({
  label = 'Thinking',
  detail,
  className = '',
}: {
  label?: string;
  detail?: string;
  className?: string;
}) {
  const [shown, setShown] = useState(() => ({ label, variant: pickThinkingVariant(lastVariant) }));
  if (shown.label !== label) {
    setShown({ label, variant: pickThinkingVariant(shown.variant) });
  }
  const variant = shown.variant;
  useEffect(() => {
    lastVariant = variant;
  }, [variant]);

  return (
    <div className={'thinking-row ' + className} role="status">
      <span className={`thinking-mark thinking-mark-${variant}`} aria-hidden>
        <MarkArt variant={variant} />
      </span>
      <span className="thinking-label">{label}</span>
      {detail ? <span className="thinking-detail">{detail}</span> : null}
    </div>
  );
}
