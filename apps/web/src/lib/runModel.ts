import type { AvailableModel, Run, Session } from '@redcell/api-client';
import { customModel, type ProviderRef } from './customModel';

type Preferred = { provider?: string | null; model?: string | null };

function find(models: AvailableModel[], ready: ProviderRef[], want: Preferred): AvailableModel | undefined {
  if (!want.model) return undefined;
  const provider = ready.find((p) => p.id === want.provider);
  return (
    (want.provider ? models.find((m) => m.model === want.model && m.provider === want.provider) : undefined) ??
    (provider ? customModel(provider, want.model) : undefined) ??
    models.find((m) => m.model === want.model)
  );
}

export function latestRun(runs: Run[] | undefined): Run | undefined {
  if (!runs || runs.length === 0) return undefined;
  return [...runs]
    .filter((r) => !!r.model)
    .sort((a, b) => (a.startedAt < b.startedAt ? 1 : a.startedAt > b.startedAt ? -1 : 0))[0];
}

export function initialRunModel(
  models: AvailableModel[],
  session: Pick<Session, 'provider' | 'model'> | undefined,
  runs: Run[] | undefined,
  defaults: Preferred | undefined,
  ready: ProviderRef[] = [],
): AvailableModel | null {
  const latest = latestRun(runs);
  return (
    (session ? find(models, ready, session) : undefined) ??
    (latest ? find(models, ready, latest) : undefined) ??
    (defaults ? find(models, ready, defaults) : undefined) ??
    models[0] ??
    null
  );
}
