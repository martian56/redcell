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
      aria-label={full}
      className="flex-none whitespace-nowrap font-mono text-[11px] text-faint"
    >
      {short}
    </span>
  );
}
