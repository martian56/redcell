import type { AvailableModel, Run, Session } from '@redcell/api-client';

type Preferred = { provider?: string | null; model?: string | null };

function find(models: AvailableModel[], want: Preferred): AvailableModel | undefined {
  if (!want.model) return undefined;
  return (
    (want.provider ? models.find((m) => m.model === want.model && m.provider === want.provider) : undefined) ??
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
): AvailableModel | null {
  const latest = latestRun(runs);
  return (
    (session ? find(models, session) : undefined) ??
    (latest ? find(models, latest) : undefined) ??
    (defaults ? find(models, defaults) : undefined) ??
    models[0] ??
    null
  );
}
