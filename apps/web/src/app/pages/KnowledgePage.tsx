import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { EngagementMemory, KnowledgeEntry, Session } from '@redcell/api-client';
import {
  useCreateKnowledge,
  useDeleteKnowledge,
  useEngagementCount,
  useEngagementHistory,
  useKnowledge,
  useKnowledgeCount,
  useKnowledgeEntry,
  useMemorySearch,
  useSessions,
  useUpdateKnowledge,
} from '@/features/hooks';
import { KNOWLEDGE_ORIGINS, knowledgeOrigin, originLabel, type KnowledgeOrigin } from '@/lib/knowledge';
import { cn } from '@/lib/cn';
import { errorStatus } from '@/lib/errors';
import { timeAgo } from '@/lib/format';
import { toast } from '@/components/ui/toast';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { Dialog } from '@/components/ui/Dialog';
import { Icon } from '@/components/ui/Icon';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { errorDetail } from '@/lib/errors';
import { oneOf, useUrlState } from '@/lib/urlState';
import { runPath, sessionPath } from '../useConsoleRun';
import { IndexProgress } from './IndexProgress';

const TAB_IDS = ['knowledge', 'engagements'] as const;
type Tab = (typeof TAB_IDS)[number];

const ORIGIN_FILTERS: { id: KnowledgeOrigin | 'all'; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'learned', label: 'Learned from runs' },
  { id: 'imported', label: 'Imported' },
  { id: 'operator', label: 'Written by the operator' },
];

const NOTHING_FROM: Record<KnowledgeOrigin | 'all', string> = {
  all: 'No knowledge entries yet. Runs save what they learn here when they finish, and you can add your own.',
  learned: 'No run has saved a lesson yet. Lessons are saved when a run finishes.',
  imported: 'No imported references.',
  operator: 'You have not written any entries yet.',
};

const CATEGORIES = ['technique', 'pitfall', 'vulnerability', 'configuration', 'credential', 'general'];

function preview(text: string) {
  const chars = Array.from(text);
  return chars.length > 200 ? `${chars.slice(0, 200).join('').trimEnd()}...` : text;
}

function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  return (
    <span className="flex items-center gap-1.5" style={{ fontSize: 11 }}>
      <span
        style={{
          width: 48,
          height: 4,
          borderRadius: 2,
          background: 'var(--line)',
          display: 'inline-block',
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        <span
          style={{
            position: 'absolute',
            left: 0,
            top: 0,
            bottom: 0,
            width: `${pct}%`,
            background: pct >= 80 ? 'var(--ok)' : pct >= 50 ? 'var(--med)' : 'var(--crit)',
            borderRadius: 2,
          }}
        />
      </span>
      <span className="mono" style={{ color: 'var(--tx-3)' }}>{pct}%</span>
    </span>
  );
}

function Origin({ entry, sessions }: { entry: KnowledgeEntry; sessions: Session[] | undefined }) {
  const learned = knowledgeOrigin(entry.source) === 'learned';
  const count = entry.sourceSessions.length;
  const session = learned ? sessions?.find((s) => s.id === entry.sourceSessions[0]) : undefined;
  return (
    <span className="flex flex-col gap-0.5" style={{ fontSize: 11, color: 'var(--tx-3)' }}>
      {learned && session ? (
        <span>
          Learned from a run in{' '}
          <Link className="underline hover:text-text" to={runLink(session.id, entry.externalId)}>
            {session.name}
          </Link>
        </span>
      ) : entry.url ? (
        <a className="underline hover:text-text" href={entry.url} target="_blank" rel="noopener noreferrer">
          {originLabel(entry.source)}
        </a>
      ) : (
        <span>{originLabel(entry.source)}</span>
      )}
      {count > 0 && <span>{learned ? 'Seen' : 'Confirmed'} in {count === 1 ? '1 session' : `${count} sessions`}</span>}
    </span>
  );
}

function runLink(sessionId: string, runId: string | null | undefined): string {
  return runId ? runPath(sessionId, runId) : sessionPath(sessionId);
}

function KnowledgeDialog({
  open,
  onClose,
  initial,
  onSave,
  saving,
}: {
  open: boolean;
  onClose: () => void;
  initial?: KnowledgeEntry;
  onSave: (data: { content: string; category: string; tags: string[]; confidence: number }) => void;
  saving: boolean;
}) {
  const [content, setContent] = useState(initial?.content ?? '');
  const [category, setCategory] = useState(initial?.category ?? 'technique');
  const [tags, setTags] = useState(initial?.tags?.join(', ') ?? '');
  const [confidence, setConfidence] = useState(String(initial?.confidence ?? 1.0));

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={initial ? 'Edit knowledge entry' : 'Add knowledge entry'}
      width={520}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button
            type="button"
            className="btn pri"
            disabled={saving || !content.trim()}
            onClick={() =>
              onSave({
                content: content.trim(),
                category,
                tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
                confidence: Math.min(1, Math.max(0, parseFloat(confidence) || 1.0)),
              })
            }
          >
            {initial ? 'Update' : 'Add'}
          </button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <label className="flex flex-col gap-1 text-xs font-medium">
          Content
          <textarea
            className="textarea"
            rows={4}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Describe the technique, pattern, or finding..."
          />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium">
          Category
          <div className="flex gap-1.5 flex-wrap">
            {CATEGORIES.map((c) => (
              <button
                key={c}
                type="button"
                className={`chip${c === category ? ' active' : ''}`}
                onClick={() => setCategory(c)}
              >
                {c}
              </button>
            ))}
          </div>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium">
          Tags (comma-separated)
          <input
            className="input"
            value={tags}
            onChange={(e) => setTags(e.target.value)}
            placeholder="e.g. sqli, auth-bypass"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium">
          Confidence (0.0 to 1.0)
          <input
            className="input"
            type="number"
            step="0.1"
            min="0"
            max="1"
            value={confidence}
            onChange={(e) => setConfidence(e.target.value)}
          />
        </label>
      </div>
    </Dialog>
  );
}

function EngagementDialog({ memory, sessions, onClose }: {
  memory: EngagementMemory;
  sessions: Session[] | undefined;
  onClose: () => void;
}) {
  const session = sessions?.find((s) => s.id === memory.sessionId);
  const summaryRef = useRef<HTMLDivElement>(null);
  const [opener] = useState(() => document.activeElement);
  useEffect(() => {
    summaryRef.current?.focus();
    return () => {
      if (opener instanceof HTMLElement) opener.focus();
    };
  }, [opener]);
  return (
    <Dialog open onClose={onClose} title="Engagement summary" width={680}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2" style={{ fontSize: 11, color: 'var(--tx-3)' }}>
          <span className="tagpill" style={{ fontSize: 10, padding: '1px 6px' }}>{memory.category}</span>
          <span>{timeAgo(memory.createdAt)}</span>
          <Link className="underline hover:text-text" to={runLink(memory.sessionId, memory.runId)}>
            {session?.name ?? 'Open run'}
          </Link>
          {memory.tags.length > 0 && <span>{memory.tags.join(', ')}</span>}
        </div>
        <div
          ref={summaryRef}
          tabIndex={0}
          role="region"
          aria-label="Full summary"
          className="max-h-[60vh] overflow-y-auto phone:max-h-none phone:overflow-visible"
          style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize: 13 }}
        >
          {memory.summary}
        </div>
      </div>
    </Dialog>
  );
}

function ListFooter({ shown, total, more, loading, failed, onMore }: {
  shown: number;
  total: number | undefined;
  more: boolean;
  loading: boolean;
  failed: boolean;
  onMore: () => void;
}) {
  return (
    <div className="flex items-center justify-center gap-3" style={{ padding: '10px 14px' }}>
      <span role="status" className="meta">
        {total === undefined ? `Showing ${shown}` : `Showing ${shown} of ${Math.max(shown, total)}`}
      </span>
      {failed && <span role="alert" className="meta">Could not load more.</span>}
      {more && (total === undefined || shown < total) && (
        <button type="button" className="btn sm" disabled={loading} onClick={onMore}>
          {loading ? 'Loading...' : 'Load more'}
        </button>
      )}
    </div>
  );
}

export function KnowledgePage() {
  const [tab, setTab] = useUrlState<Tab>('tab', { default: 'knowledge', parse: oneOf(TAB_IDS) });
  const [submitted, setSubmitted] = useUrlState<string>('q', { default: '' });
  const [origin, setOrigin] = useUrlState<KnowledgeOrigin | 'all'>('origin', {
    default: 'all',
    parse: oneOf(KNOWLEDGE_ORIGINS),
  });
  const [selected, setSelected] = useUrlState<string>('entry', { default: '', history: 'replace' });
  const [searchQuery, setSearchQuery] = useState(submitted);
  const [editing, setEditing] = useState<KnowledgeEntry | null>(null);
  const [adding, setAdding] = useState(false);
  const addRound = useRef(0);

  const [openMemory, setOpenMemory] = useState<EngagementMemory | null>(null);

  const engagementsQuery = useEngagementHistory();
  const { data: engagementCount } = useEngagementCount();
  const { data: engagements, isLoading: loadingEng } = engagementsQuery;
  const knowledgeQuery = useKnowledge(origin === 'all' ? undefined : origin);
  const { data: knowledge, isLoading: loadingKnow } = knowledgeQuery;
  const { data: knowledgeCount } = useKnowledgeCount(origin === 'all' ? undefined : origin);
  const { data: sessions } = useSessions();
  const createKnowledge = useCreateKnowledge();
  const updateKnowledge = useUpdateKnowledge();
  const deleteKnowledge = useDeleteKnowledge();
  const searchMutation = useMemorySearch();
  const [confirm, confirmDialog] = useConfirm();

  const searchResults = searchMutation.data;
  const isSearching = searchMutation.isPending;
  const hasSearched = !!searchQuery && searchMutation.isSuccess;
  const searchError =
    submitted && searchMutation.isError
      ? (errorDetail(searchMutation.error) ?? 'The search could not be completed. Please try again.')
      : null;

  const { mutate: runSearch, reset: resetSearch } = searchMutation;
  const searched = useRef<string | null>(null);
  useEffect(() => {
    if (searched.current === submitted) return;
    searched.current = submitted;
    setSearchQuery(submitted);
    if (submitted) runSearch(submitted);
    else resetSearch();
  }, [submitted, runSearch, resetSearch]);

  const doSearch = () => {
    const q = searchQuery.trim();
    if (!q) return;
    if (q === submitted) runSearch(q);
    else setSubmitted(q);
  };

  const engList = useMemo(() => engagements ?? [], [engagements]);
  const listed = useMemo(() => knowledge ?? [], [knowledge]);
  const unlisted = !!selected && !!knowledge && !listed.some((k) => k.id === selected);
  const { data: linked, error: linkError } = useKnowledgeEntry(unlisted ? selected : null);
  const knowList = useMemo(
    () => (unlisted && linked && (origin === 'all' || knowledgeOrigin(linked.source) === origin) ? [linked, ...listed] : listed),
    [unlisted, linked, listed, origin],
  );

  const selectedNow = useRef(selected);
  selectedNow.current = selected;
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const selectedRow = useRef<HTMLTableRowElement>(null);
  const shown = tab === 'knowledge' && knowList.some((k) => k.id === selected);
  useEffect(() => {
    if (shown) selectedRow.current?.scrollIntoView?.({ block: 'nearest' });
  }, [shown, selected]);

  const handleCreate = async (data: { content: string; category: string; tags: string[]; confidence: number }) => {
    const round = addRound.current;
    try {
      await createKnowledge.mutateAsync(data);
      toast('Knowledge entry created', 'success');
      if (addRound.current === round) setAdding(false);
    } catch {
      toast('Failed to create entry', 'error');
    }
  };

  const handleUpdate = async (data: { content: string; category: string; tags: string[]; confidence: number }) => {
    if (!editing) return;
    try {
      await updateKnowledge.mutateAsync({ id: editing.id, input: data });
      toast('Knowledge entry updated', 'success');
      setEditing(null);
    } catch {
      toast('Failed to update entry', 'error');
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteKnowledge.mutateAsync(id);
      if (mounted.current && id === selectedNow.current) setSelected('');
      toast('Knowledge entry deleted', 'success');
    } catch {
      toast('Failed to delete entry', 'error');
    }
  };

  const openEntry = (entry: KnowledgeEntry) => {
    setTab('knowledge');
    if (origin !== 'all' && knowledgeOrigin(entry.source) !== origin) setOrigin('all');
    setSelected(entry.id);
    if (entry.id === selected) selectedRow.current?.scrollIntoView?.({ block: 'nearest' });
  };

  const askDelete = (entry: { id: string; content: string }) =>
    confirm({
      title: 'Delete knowledge entry',
      body: `Delete "${entry.content.length > 160 ? `${entry.content.slice(0, 160).trimEnd()}...` : entry.content}"? This cannot be undone.`,
      action: 'Delete',
      run: () => void handleDelete(entry.id),
    });

  return (
    <div className="wrap">
      {confirmDialog}
      <div className="filters">
        <div className="flex gap-2">
          <button
            type="button"
            aria-pressed={tab === 'knowledge'}
            className={`chip${tab === 'knowledge' ? ' active' : ''}`}
            onClick={() => setTab('knowledge')}
          >
            Knowledge Base
          </button>
          <button
            type="button"
            aria-pressed={tab === 'engagements'}
            className={`chip${tab === 'engagements' ? ' active' : ''}`}
            onClick={() => setTab('engagements')}
          >
            Engagement History
          </button>
        </div>
        <div className="grow" />
        <div className="flex gap-2 items-center">
          <input
            className="input"
            style={{ width: 240 }}
            data-unsaved={false}
            placeholder="Semantic search..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') doSearch(); }}
          />
          <button type="button" className="btn sm" disabled={isSearching || !searchQuery.trim()} onClick={doSearch}>
            Search
          </button>
        </div>
        {tab === 'knowledge' && (
          <button type="button" className="btn pri sm" onClick={() => setAdding(true)}>
            <Icon name="plus" size={14} />
            Add entry
          </button>
        )}
      </div>

      <IndexProgress />

      {(searchError || (hasSearched && searchResults)) && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="card-h" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>Search results for "{submitted}"</span>
            <button
              type="button"
              className="btn sm"
              onClick={() => setSubmitted('')}
            >
              Clear
            </button>
          </div>
          <div className="card-b" style={{ padding: 0 }}>
            {searchError ? (
              <div role="alert" className="meta" style={{ padding: 22, textAlign: 'center' }}>
                {searchError}
              </div>
            ) : !searchResults?.length ? (
              <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
                No results found. Try a different query.
              </div>
            ) : (
              searchResults.map((item, i) => {
                const isMemory = 'summary' in item;
                return (
                  <button
                    key={`sr-${i}`}
                    type="button"
                    aria-haspopup={isMemory ? 'dialog' : undefined}
                    className="fitem w-full text-left"
                    style={{ padding: '10px 14px', borderBottom: '1px solid var(--line)' }}
                    onClick={() => (isMemory ? setOpenMemory(item as EngagementMemory) : openEntry(item as KnowledgeEntry))}
                  >
                    <span className="tagpill" style={{ fontSize: 10, padding: '1px 6px', marginRight: 8 }}>
                      {isMemory ? 'engagement' : 'knowledge'}
                    </span>
                    <span className="ftt">
                      {preview(isMemory ? (item as EngagementMemory).summary : (item as KnowledgeEntry).content)}
                    </span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}

      {tab === 'engagements' && (
        <div className="card">
          <div className="card-b" style={{ padding: 0 }}>
            {loadFailed(engagementsQuery) ? (
              <LoadError what="the engagement history" onRetry={engagementsQuery.refetch} />
            ) : loadingEng ? (
              <div className="meta" style={{ padding: 22, textAlign: 'center' }}>Loading...</div>
            ) : engList.length === 0 ? (
              <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
                No engagement memories yet. Memories are captured automatically when runs complete.
              </div>
            ) : (
              <table className="tbl tbl-cards panel-cards">
                <thead>
                  <tr>
                    <th>Summary</th>
                    <th style={{ width: 100 }}>Category</th>
                    <th style={{ width: 100 }}>Tags</th>
                    <th style={{ width: 90 }}>Date</th>
                  </tr>
                </thead>
                <tbody>
                  {engList.map((m) => (
                    <tr key={m.id} className="row">
                      <td className="panel-card-stack">
                        <button type="button" aria-haspopup="dialog" className="block text-left" onClick={() => setOpenMemory(m)}>
                          <span className="block max-w-[500px] truncate phone:line-clamp-3 phone:max-w-none phone:whitespace-normal">
                            {m.summary.split('\n')[0]}
                          </span>
                          {m.summary.split('\n').length > 1 && (
                            <span style={{ fontSize: 11, color: 'var(--tx-4)' }}>
                              +{m.summary.split('\n').length - 1} more lines
                            </span>
                          )}
                        </button>
                      </td>
                      <td data-label="Category">
                        <span className="tagpill" style={{ fontSize: 10, padding: '1px 6px' }}>{m.category}</span>
                      </td>
                      <td data-label="Tags">
                        {m.tags.length > 0 && (
                          <span style={{ fontSize: 11, color: 'var(--tx-3)' }}>
                            {m.tags.slice(0, 3).join(', ')}
                            {m.tags.length > 3 && ` +${m.tags.length - 3}`}
                          </span>
                        )}
                      </td>
                      <td className="meta" data-label="Date">{timeAgo(m.createdAt)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {engList.length > 0 && (
              <ListFooter
                shown={engList.length}
                total={engagementCount?.total}
                more={engagementsQuery.hasNextPage}
                loading={engagementsQuery.isFetchingNextPage}
                failed={engagementsQuery.isFetchNextPageError}
                onMore={() => void engagementsQuery.fetchNextPage()}
              />
            )}
          </div>
        </div>
      )}

      {tab === 'knowledge' && (
        <div className="seg flex-wrap" style={{ width: 'fit-content', marginBottom: 14 }} role="group" aria-label="Origin">
          {ORIGIN_FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              className={origin === f.id ? 'on' : ''}
              aria-pressed={origin === f.id}
              onClick={() => setOrigin(f.id)}
            >
              {f.label}
            </button>
          ))}
        </div>
      )}

      {tab === 'knowledge' && unlisted && errorStatus(linkError) === 404 && (
        <div role="status" className="meta" style={{ marginBottom: 14 }}>
          The linked entry no longer exists.
        </div>
      )}

      {tab === 'knowledge' && (
        <div className="card">
          <div className="card-b" style={{ padding: 0 }}>
            {loadFailed(knowledgeQuery) ? (
              <LoadError what="the knowledge entries" onRetry={knowledgeQuery.refetch} />
            ) : loadingKnow ? (
              <div className="meta" style={{ padding: 22, textAlign: 'center' }}>Loading...</div>
            ) : knowList.length === 0 ? (
              <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
                {NOTHING_FROM[origin]}
              </div>
            ) : (
              <table className="tbl tbl-cards panel-cards">
                <thead>
                  <tr>
                    <th>Content</th>
                    <th style={{ width: 100 }}>Category</th>
                    <th style={{ width: 170 }}>Origin</th>
                    <th style={{ width: 80 }}>Confidence</th>
                    <th style={{ width: 100 }}>Tags</th>
                    <th style={{ width: 90 }}>Updated</th>
                    <th style={{ width: 80 }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {knowList.map((k) => (
                    <tr
                      key={k.id}
                      ref={k.id === selected ? selectedRow : undefined}
                      className={`row${k.id === selected ? ' sel' : ''}`}
                      aria-current={k.id === selected ? 'true' : undefined}
                    >
                      <td className="panel-card-stack">
                        <button
                          type="button"
                          aria-expanded={k.id === selected}
                          className={cn(
                            'block max-w-[400px] text-left phone:max-w-none',
                            k.id === selected
                              ? 'whitespace-pre-wrap [overflow-wrap:anywhere]'
                              : 'truncate phone:line-clamp-3 phone:whitespace-normal',
                          )}
                          onClick={() => setSelected(k.id === selected ? '' : k.id)}
                        >
                          {k.content}
                        </button>
                      </td>
                      <td data-label="Category">
                        <span className="tagpill" style={{ fontSize: 10, padding: '1px 6px' }}>{k.category}</span>
                      </td>
                      <td data-label="Origin"><Origin entry={k} sessions={sessions} /></td>
                      <td data-label="Confidence"><ConfidenceBar value={k.confidence} /></td>
                      <td data-label="Tags">
                        {k.tags.length > 0 && (
                          <span style={{ fontSize: 11, color: 'var(--tx-3)' }}>
                            {k.tags.slice(0, 3).join(', ')}
                          </span>
                        )}
                      </td>
                      <td className="meta" data-label="Updated">{timeAgo(k.updatedAt)}</td>
                      <td className="panel-card-actions">
                        <div className="flex gap-2">
                          <button
                            type="button"
                            className="font-mono text-[11px] text-faint hover:text-text"
                            onClick={() => setEditing(k)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="font-mono text-[11px] text-faint hover:text-[color:var(--crit)]"
                            onClick={() => askDelete(k)}
                          >
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {knowList.length > 0 && (
              <ListFooter
                shown={knowList.length}
                total={knowledgeCount?.total}
                more={knowledgeQuery.hasNextPage}
                loading={knowledgeQuery.isFetchingNextPage}
                failed={knowledgeQuery.isFetchNextPageError}
                onMore={() => void knowledgeQuery.fetchNextPage()}
              />
            )}
          </div>
        </div>
      )}

      {openMemory && <EngagementDialog memory={openMemory} sessions={sessions} onClose={() => setOpenMemory(null)} />}

      {adding && (
        <KnowledgeDialog
          open
          onClose={() => {
            addRound.current += 1;
            setAdding(false);
          }}
          onSave={handleCreate}
          saving={createKnowledge.isPending}
        />
      )}

      {editing && (
        <KnowledgeDialog
          open
          onClose={() => setEditing(null)}
          initial={editing}
          onSave={handleUpdate}
          saving={updateKnowledge.isPending}
        />
      )}
    </div>
  );
}
