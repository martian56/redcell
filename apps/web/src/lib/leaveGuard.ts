type LeaveGuard = (to: string, proceed: () => void) => boolean;

let guard: LeaveGuard | null = null;

export function setLeaveGuard(next: LeaveGuard): () => void {
  guard = next;
  return () => {
    if (guard === next) guard = null;
  };
}

export function requestLeave(to: string, proceed: () => void): void {
  if (!guard || !guard(to, proceed)) proceed();
}
