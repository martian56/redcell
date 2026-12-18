const LETTERS: Record<string, string> = {
  R: 'M0,7 V0 H4 V3.6 H0 M2.2,3.6 L4,7',
  E: 'M4,0 H0 V7 H4 M0,3.5 H3.2',
  D: 'M0,0 H3 L4,1 V6 L3,7 H0 Z',
  C: 'M4,0 H0 V7 H4',
  L: 'M0,0 V7 H4',
};

const ADVANCE = 6.4;
const WORD = 'REDCELL';
const WORD_WIDTH = ADVANCE * (WORD.length - 1) + 4;

export function LogoMark({ size = 20, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M20,3 H3 V29 H29 V12"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.6"
        strokeLinecap="square"
        strokeLinejoin="miter"
      />
      <rect x="11" y="11" width="10" height="10" fill="var(--crit)" />
    </svg>
  );
}

export function Wordmark({ height = 12, className }: { height?: number; className?: string }) {
  const pad = 0.6;
  return (
    <svg
      height={height}
      viewBox={`${-pad} ${-pad} ${WORD_WIDTH + pad * 2} ${7 + pad * 2}`}
      className={className}
      role="img"
      aria-label="REDCELL"
    >
      <g fill="none" stroke="currentColor" strokeWidth="1.05" strokeLinecap="square" strokeLinejoin="miter">
        {WORD.split('').map((ch, i) => (
          <path key={i} d={LETTERS[ch]} transform={`translate(${i * ADVANCE},0)`} />
        ))}
      </g>
    </svg>
  );
}

export function Logo({ size = 20, className }: { size?: number; className?: string }) {
  return (
    <span className={`inline-flex items-center ${className ?? ''}`} style={{ gap: size * 0.5 }}>
      <LogoMark size={size} />
      <Wordmark height={size * 0.62} />
    </span>
  );
}
