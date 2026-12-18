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
    <div className={'thinking-row ' + className} role="status">
      <span className="thinking-cell" aria-hidden />
      <span className="thinking-label">{label}</span>
      {detail ? <span className="thinking-detail">{detail}</span> : null}
    </div>
  );
}
