import { useState } from 'react';
import type { ContextCompaction } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { fmtCost } from '@/lib/format';
import { compactionLine, compactionReason, type ChatCompaction, type CompactionNote } from '@/lib/compaction';
import { useCompactions } from '@/features/contextHooks';
import { Icon } from '@/components/ui/Icon';
import { Markdown } from '@/components/ui/Markdown';

function detailsOf(c: ContextCompaction): string {
  const parts = [compactionReason(c)];
  if (c.messagesDropped > 0) {
    parts.push(`${c.messagesDropped} older ${c.messagesDropped === 1 ? 'message' : 'messages'} replaced`);
  }
  if (c.costUsd > 0) parts.push(`the summary cost ${fmtCost(c.costUsd)}`);
  return `${parts.join(', ')}.`;
}

function Details({ item }: { item: ContextCompaction }) {
  const [facts, setFacts] = useState(false);
  return (
    <>
      <p className="text-[12px] text-faint">{detailsOf(item)}</p>
      {item.focus ? <p className="mt-1 text-[12px] text-muted">Asked to keep: {item.focus}</p> : null}
      {item.note ? <p className="mt-1 text-[12px] text-med">{item.note}</p> : null}
      {item.summary ? (
        <Markdown className="md-chat mt-2.5 text-[13px]">{item.summary}</Markdown>
      ) : null}
      {item.facts ? (
        <div className="mt-2.5">
          <button
            type="button"
            aria-expanded={facts}
            className="inline-flex items-center gap-1 text-[12px] text-faint hover:text-text"
            onClick={() => setFacts((f) => !f)}
          >
            <Icon name={facts ? 'chevronDown' : 'chevronRight'} size={11} />
            Facts kept from the run records
          </button>
          {facts ? (
            <div className="mt-1.5 whitespace-pre-wrap break-words text-[12px] leading-relaxed text-muted">{item.facts}</div>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

export function CompactionNoteRow({ note, inline = false }: { note: CompactionNote; inline?: boolean }) {
  const [open, setOpen] = useState(false);
  const { data, isLoading } = useCompactions(note.runId, open);
  const item = data?.find((c) => c.id === note.id);
  const rule = inline ? null : <span className="h-px flex-1 bg-border" />;
  return (
    <div className="w-full" data-compaction={note.id}>
      <div className="flex items-center gap-3">
        {rule}
        <button
          type="button"
          aria-expanded={open}
          className={cn(
            'inline-flex min-w-0 items-center gap-1 text-left text-faint transition-colors hover:text-text',
            inline ? 'text-[11px]' : 'text-[12px]',
          )}
          onClick={() => setOpen((o) => !o)}
        >
          <span className="min-w-0">{compactionLine(note)}</span>
          <Icon name={open ? 'chevronDown' : 'chevronRight'} size={11} className="flex-none" />
        </button>
        {rule}
      </div>
      {open ? (
        <div className="mt-2 max-h-96 overflow-auto rounded-xl border border-border bg-panel2 px-3.5 py-3">
          {item ? (
            <Details item={item} />
          ) : (
            <p className="text-[12px] text-faint">{isLoading ? 'Loading the summary' : 'The summary could not be loaded.'}</p>
          )}
        </div>
      ) : null}
    </div>
  );
}

export function ChatCompactionRow({ entry }: { entry: ChatCompaction }) {
  if ('before' in entry) return <CompactionNoteRow note={entry} />;
  if (entry.skipped) return <p className="text-center text-[12px] text-faint">{entry.skipped}</p>;
  return (
    <div className="msg-in flex flex-col items-end">
      <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-[20px] bg-elev px-4 py-2.5 text-[14px] leading-[1.55] text-text">
        {`/compact ${entry.asked ?? ''}`.trim()}
      </div>
    </div>
  );
}
