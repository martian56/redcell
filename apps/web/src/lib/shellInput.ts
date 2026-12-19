export type ShellInputSender = {
  push: (data: string) => void;
  isIdle: () => boolean;
  clear: () => void;
  dispose: () => void;
};

export function createShellInputSender(
  send: (data: string) => Promise<unknown>,
  onError: (err: unknown) => void,
  onIdle?: () => void,
): ShellInputSender {
  let pending = '';
  let inFlight = false;
  let disposed = false;

  const flush = (): void => {
    if (disposed || inFlight || !pending) return;
    const batch = pending;
    pending = '';
    inFlight = true;
    let request: Promise<unknown>;
    try {
      request = send(batch);
    } catch (err) {
      request = Promise.reject(err);
    }
    request
      .catch((err: unknown) => {
        if (!disposed) onError(err);
      })
      .finally(() => {
        inFlight = false;
        flush();
        if (!disposed && !inFlight) onIdle?.();
      });
  };

  return {
    push: (data) => {
      if (disposed || !data) return;
      pending += data;
      flush();
    },
    isIdle: () => !inFlight && !pending,
    clear: () => {
      pending = '';
    },
    dispose: () => {
      disposed = true;
      pending = '';
    },
  };
}
