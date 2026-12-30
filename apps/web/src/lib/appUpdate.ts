type Field = HTMLInputElement | HTMLTextAreaElement;

const NOT_TYPED = ['checkbox', 'radio', 'file'];

const isField = (el: EventTarget | null): el is Field =>
  el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && !NOT_TYPED.includes(el.type));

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
    return (
      [...touched].some((el) => !el.closest('[data-unsaved]')) ||
      !!document.querySelector('[data-unsaved="true"], [role="dialog"][aria-modal="true"]')
    );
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

export function appUpdateOptions(busy: () => boolean, reload: () => void = () => window.location.reload()) {
  return {
    immediate: true,
    onRegisteredSW(_swUrl: string, registration: ServiceWorkerRegistration | undefined) {
      if (registration) {
        setInterval(() => void registration.update(), 60_000);
      }
    },
    onNeedReload() {
      whenFree(busy, reload);
    },
  };
}
