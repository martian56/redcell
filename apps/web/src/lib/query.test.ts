import { afterEach, describe, expect, it, vi } from 'vitest';
import { onlineManager, QueryObserver } from '@tanstack/react-query';
import { queryClient } from './query';

describe('the query client', () => {
  afterEach(() => {
    onlineManager.setOnline(true);
    queryClient.clear();
  });

  it('still asks the API while the browser thinks it is offline', async () => {
    onlineManager.setOnline(false);
    const load = queryClient.fetchQuery({ queryKey: ['offline'], queryFn: async () => 'loaded' });
    await expect(Promise.race([load, new Promise((r) => setTimeout(() => r('paused'), 500))])).resolves.toBe('loaded');
  });

  it('loads what failed offline once the network is back', async () => {
    queryClient.mount();
    onlineManager.setOnline(false);
    const observer = new QueryObserver(queryClient, {
      queryKey: ['reconnect'],
      queryFn: async () => {
        if (!onlineManager.isOnline()) throw new TypeError('Failed to fetch');
        return 'loaded';
      },
      retry: false,
    });
    const stop = observer.subscribe(() => undefined);
    try {
      await vi.waitFor(() => expect(observer.getCurrentResult().isError).toBe(true));
      onlineManager.setOnline(true);
      await vi.waitFor(() => expect(observer.getCurrentResult().data).toBe('loaded'));
    } finally {
      stop();
      queryClient.unmount();
    }
  });
});
