const DATE_HEADER_STEP_MS = 1000;

let offsetMs = 0;

export function serverNow(): number {
  return Date.now() + offsetMs;
}

export function noteServerDate(date: string | null, sentAt: number, receivedAt: number): void {
  const serverMs = date ? Date.parse(date) : Number.NaN;
  if (Number.isNaN(serverMs) || receivedAt < sentAt) return;
  const lowest = serverMs - receivedAt;
  const highest = serverMs + DATE_HEADER_STEP_MS - sentAt;
  offsetMs = Math.min(Math.max(offsetMs, lowest), highest);
}
