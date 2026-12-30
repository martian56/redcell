import { ModelMeta } from '@/components/ui/ModelMeta';
import { useModelFacts } from './hooks';

export function ModelFactsLine({
  provider,
  model,
  className,
}: {
  provider?: string | null;
  model: string | null | undefined;
  className?: string;
}) {
  const facts = useModelFacts(provider, model);
  if (!model || facts === undefined) return null;
  return <ModelMeta facts={facts} className={className} />;
}
