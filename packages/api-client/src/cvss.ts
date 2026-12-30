export function roundHalfEvenOneDecimal(value: number): number {
  const [intPart = '0', frac = '0'] = value.toFixed(20).split('.');
  const tenth = Number(frac[0] ?? '0');
  const base = Number(intPart) * 10 + tenth;
  const rest = frac.slice(1);
  if (!rest) return base / 10;
  const half = `5${'0'.repeat(rest.length - 1)}`;
  if (rest > half) return (base + 1) / 10;
  if (rest < half) return base / 10;
  return (base % 2 === 0 ? base : base + 1) / 10;
}
