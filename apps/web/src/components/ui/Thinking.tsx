export function Thinking({
  label = 'Thinking',
  detail,
  className = '',
}: {
  label?: string;
  detail?: string;
  className?: string;
}) {
  return (
    <div
      className={
        'thinking-bubble self-start flex max-w-[85%] items-start gap-2.5 rounded-[var(--radius)] border border-border bg-panel2 px-3 py-2 ' +
        className
      }
    >
      <span className="thinking mt-0.5" aria-hidden>
        <span className="dot" />
        <span className="dot" />
        <span className="dot" />
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="font-mono text-[9px] font-bold uppercase tracking-wider text-accent">{label}</span>
        {detail ? (
          <span className="line-clamp-2 text-[11px] italic leading-snug text-muted">{detail}</span>
        ) : null}
      </span>
    </div>
  );
}
