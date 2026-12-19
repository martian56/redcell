import type { AvailableModel } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { modelMetaText } from '@/lib/modelMeta';

export function ModelMeta({
  facts,
  className,
}: {
  facts: Pick<AvailableModel, 'inputPrice' | 'outputPrice' | 'priceNote' | 'context'> | null | undefined;
  className?: string;
}) {
  return <span className={cn('text-[11px] text-faint', className)}>{modelMetaText(facts)}</span>;
}
