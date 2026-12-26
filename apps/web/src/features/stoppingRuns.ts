import { useMutationState } from '@tanstack/react-query';

export const STOP_RUN_KEY = ['stop-run'];

export function useStoppingRuns(): string[] {
  return useMutationState({
    filters: { mutationKey: STOP_RUN_KEY, status: 'pending' },
    select: (m) => m.state.variables as string,
  });
}
