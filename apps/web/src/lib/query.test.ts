import { afterEach, describe, expect, it } from 'vitest';
import { onlineManager } from '@tanstack/react-query';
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
});
