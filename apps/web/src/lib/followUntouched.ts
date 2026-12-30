const MODEL_CHOICE = ['provider', 'model', 'main', 'mode'];

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export function followUntouched<T>(before: T, edited: T, next: T): T {
  if (next && typeof next === 'object' && !Array.isArray(next) && before && edited) {
    const choiceDiffers = (from: T) =>
      MODEL_CHOICE.some((key) => {
        const k = key as keyof T;
        if (key === 'main') return !!edited[k] !== !!from[k];
        return edited[k] !== undefined && !same(edited[k], from[k]);
      });
    const choice = choiceDiffers(before) && choiceDiffers(next) ? edited : next;
    return Object.fromEntries(
      Object.keys({ ...next, ...edited }).map((key) => {
        const k = key as keyof T;
        return [k, MODEL_CHOICE.includes(key) ? choice[k] : followUntouched(before[k], edited[k], next[k])];
      }),
    ) as T;
  }
  return same(edited, before) ? next : edited;
}
