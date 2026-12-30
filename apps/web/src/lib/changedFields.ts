export function changedFields<K extends string, T extends Record<K, string>>(
  before: T,
  after: T,
  keys: readonly K[],
): Partial<Pick<T, K>> {
  const changed = keys.filter((k) => after[k].trim() !== before[k].trim()).map((k) => [k, after[k].trim()]);
  return Object.fromEntries(changed) as Partial<Pick<T, K>>;
}
