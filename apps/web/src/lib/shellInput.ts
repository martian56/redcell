export type ShellInputSender = {
  push: (data: string) => void;
  dispose: () => void;
};

export function createShellInputSender(
  send: (data: string) => Promise<unknown>,
  onError: (err: unknown) => void,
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
      });
  };

  return {
    push: (data) => {
      if (disposed || !data) return;
      pending += data;
      flush();
    },
    dispose: () => {
      disposed = true;
      pending = '';
    },
  };
}
