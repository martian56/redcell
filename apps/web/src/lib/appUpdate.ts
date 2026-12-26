type Field = HTMLInputElement | HTMLTextAreaElement;

const isField = (el: EventTarget | null): el is Field =>
  el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;

export function trackUnsavedInput(): () => boolean {
  const touched = new Set<Field>();
  document.addEventListener(
    'input',
    (e) => {
      if (isField(e.target) && !e.target.closest('.xterm')) touched.add(e.target);
    },
    true,
  );
  return () => {
    for (const el of touched) if (!el.isConnected || !el.value) touched.delete(el);
    return touched.size > 0 || !!document.querySelector('[role="dialog"][aria-modal="true"]');
  };
}

let waiting: ReturnType<typeof setInterval> | undefined;

export function whenFree(busy: () => boolean, run: () => void, every = 3000) {
  clearInterval(waiting);
  if (!busy()) {
    run();
    return;
  }
  waiting = setInterval(() => {
    if (busy()) return;
    clearInterval(waiting);
    run();
  }, every);
}
