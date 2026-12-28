export const START_PLACEHOLDER = 'A URL, an IP, a repo or a CTF room';

function DrawnMark({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <path
        d="M20,3 H3 V29 H29 V12"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.6"
        strokeLinecap="square"
        strokeLinejoin="miter"
        pathLength={100}
        className="start-mark-line"
      />
      <rect x="11" y="11" width="10" height="10" fill="var(--crit)" className="start-mark-cell" />
    </svg>
  );
}

export function StartHead({ leaving }: { leaving: boolean }) {
  return (
    <div
      className={`mb-7 flex flex-col items-center gap-5 text-text transition-opacity duration-200 ${
        leaving ? 'opacity-0' : 'opacity-100'
      }`}
    >
      <DrawnMark size={52} />
      <h1 className="text-[26px] font-medium tracking-[-0.015em]">What are you testing?</h1>
    </div>
  );
}
