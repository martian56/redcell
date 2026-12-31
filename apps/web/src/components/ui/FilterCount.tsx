export function FilterCount({
  shown,
  total,
  filtered,
  noun,
}: {
  shown: number;
  total: number;
  filtered: boolean;
  noun: string;
}) {
  const short = filtered ? `${shown} of ${total}` : String(total);
  const full = filtered ? `${shown} of ${total} ${noun}` : `${total} ${noun}`;
  return (
    <span
      role="status"
      className="relative flex-none whitespace-nowrap font-mono text-[11px] text-faint"
    >
      <span aria-hidden="true">{short}</span>
      <span className="sr-only">{full}</span>
    </span>
  );
}
