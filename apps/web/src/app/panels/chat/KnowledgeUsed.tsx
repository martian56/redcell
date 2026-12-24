import { useState } from 'react';
import type { MouseEvent } from 'react';
import { useConsoleNavigate } from '@/lib/popout';
import { knowledgeEntryPath, originLabel, uniqueEntries, usedLabel, type KnowledgeUse } from '@/lib/knowledge';

export function KnowledgeUsed({ uses }: { uses: KnowledgeUse[] }) {
  const [open, setOpen] = useState(false);
  const navigate = useConsoleNavigate();
  const entries = uniqueEntries(uses);

  const follow = (e: MouseEvent, to: string) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
  };

  return (
    <div className="w-full">
      <button
        type="button"
        aria-expanded={open}
        className="text-[12px] text-faint transition-colors hover:text-text"
        onClick={() => setOpen((o) => !o)}
      >
        {usedLabel(entries.length)}
      </button>
      {open ? (
        <ul className="mt-1.5 max-h-72 overflow-auto rounded-xl border border-border bg-panel2 py-1">
          {entries.map((e) => (
            <li key={e.id}>
              <a
                href={knowledgeEntryPath(e.id)}
                onClick={(ev) => follow(ev, knowledgeEntryPath(e.id))}
                className="flex flex-col gap-0.5 px-3 py-1.5 hover:bg-elev"
              >
                <span className="break-words text-[12px] leading-relaxed text-text">{e.text}</span>
                <span className="text-[11px] text-faint">
                  {e.category}, {originLabel(e.source).toLowerCase()}
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
