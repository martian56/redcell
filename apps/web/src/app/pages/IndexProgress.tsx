import { useEmbeddingIndex } from '@/features/hooks';

export function IndexProgress() {
  const { data } = useEmbeddingIndex();
  if (!data?.total) return null;
  if (data.available && data.indexed >= data.total) return null;
  return (
    <div role="status" className="meta" style={{ marginBottom: 14 }}>
      {data.available
        ? `Indexing ${data.indexed} of ${data.total} entries`
        : `Entries are matched by keywords for now: ${data.reason}.`}
    </div>
  );
}
