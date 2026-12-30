export function argumentText(value: unknown): string {
  if (typeof value !== 'string') return JSON.stringify(value, null, 2);
  if (value.trim() === '' || value.startsWith('"')) return `"${value}"`;
  try {
    const parsed: unknown = JSON.parse(value);
    const isPlainText = typeof parsed === 'object' && parsed !== null && JSON.stringify(parsed, null, 2) !== value;
    return isPlainText ? value : `"${value}"`;
  } catch {
    return value;
  }
}

export function CallArguments({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args);
  if (entries.length === 0) return <span className="text-faint">none</span>;
  return (
    <dl className="flex flex-col gap-1.5">
      {entries.map(([name, value]) => (
        <div key={name}>
          <dt className="text-[10px] text-faint">{name}</dt>
          <dd className="whitespace-pre-wrap text-text [overflow-wrap:anywhere]">
            {argumentText(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}
