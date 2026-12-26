const CHECK_MS = 4_000;
const TAKEOVER_MS = 8_000;

function within<T>(work: Promise<T>, ms: number): Promise<T | undefined> {
  return Promise.race([work, new Promise<undefined>((done) => setTimeout(() => done(undefined), ms))]);
}

async function takeNewVersion(sw: ServiceWorkerContainer): Promise<void> {
  const registration = await within(sw.getRegistration(), CHECK_MS);
  if (!registration) return;
  await within(registration.update(), CHECK_MS);
  if (!registration.installing && !registration.waiting) return;
  await within(
    new Promise<void>((done) => sw.addEventListener('controllerchange', () => done(), { once: true })),
    TAKEOVER_MS,
  );
}

export async function refreshApp(reload: () => void = () => window.location.reload()): Promise<void> {
  const sw = typeof navigator !== 'undefined' ? navigator.serviceWorker : undefined;
  if (sw) {
    try {
      await takeNewVersion(sw);
    } catch {
      reload();
      return;
    }
  }
  reload();
}
