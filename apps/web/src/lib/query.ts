import { MutationCache, QueryClient } from '@tanstack/react-query';
import { toast } from '@/components/ui/toast';
import { errorDetail, errorStatus } from '@/lib/errors';

declare module '@tanstack/react-query' {
  interface Register {
    mutationMeta: { handled?: boolean; failure?: string };
  }
}

export function failureMessage(err: unknown, failure?: string): string {
  const said = errorDetail(err);
  if (said) return said;
  if (failure) return failure;
  return errorStatus(err) === null
    ? 'Could not reach the server. Try again in a moment.'
    : 'The server could not do that. Try again in a moment.';
}

export const mutationCache = new MutationCache({
  onError: (err, _variables, _result, mutation) => {
    if (mutation.meta?.handled || mutation.options.onError) return;
    toast(failureMessage(err, mutation.meta?.failure), 'error');
  },
});

export const queryClient = new QueryClient({
  mutationCache,
  defaultOptions: {
    queries: {
      networkMode: 'always',
      refetchOnReconnect: true,
      staleTime: 5_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
    mutations: {
      networkMode: 'always',
    },
  },
});
