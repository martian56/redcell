export function plainVersion(v: string): string {
  return v.trim().replace(/^v/i, '');
}

function parts(v: string): number[] {
  return plainVersion(v)
    .split('-')[0]!
    .split('.')
    .map((p) => Number.parseInt(p.replace(/\D/g, ''), 10) || 0);
}

export function compareVersions(a: string, b: string): number {
  const x = parts(a);
  const y = parts(b);
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] ?? 0) - (y[i] ?? 0);
    if (d !== 0) return d > 0 ? 1 : -1;
  }
  return 0;
}
