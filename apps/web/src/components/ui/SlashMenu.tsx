import { useEffect, useRef } from 'react';
import { cn } from '@/lib/cn';
import type { SlashItem } from '@/lib/slashCommands';

export interface ChatCommand extends SlashItem {
  run: () => void;
  leavesComposer?: boolean;
  takesText?: boolean;
}

export function SlashMenu({
  listId,
  items,
  active,
  onPick,
  onHover,
}: {
  listId: string;
  items: ChatCommand[];
  active: number;
  onPick: (item: ChatCommand) => void;
  onHover: (index: number) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const row = listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    row?.scrollIntoView?.({ block: 'nearest' });
  }, [active]);

  const groups: { group: string; rows: { item: ChatCommand; index: number }[] }[] = [];
  items.forEach((item, index) => {
    const last = groups[groups.length - 1];
    if (last && last.group === item.group) last.rows.push({ item, index });
    else groups.push({ group: item.group, rows: [{ item, index }] });
  });

  return (
    <div className="absolute bottom-full left-0 right-0 z-20 mb-2 overflow-hidden rounded-xl border border-border2 bg-panel shadow-lg">
      <div
        ref={listRef}
        id={listId}
        role="listbox"
        aria-label="Commands and playbooks"
        className="max-h-64 overflow-auto py-1"
      >
        {groups.map((g) => (
          <div key={g.group} role="group" aria-labelledby={`${listId}-${g.group}`}>
            <div id={`${listId}-${g.group}`} className="px-3 pb-1 pt-2 text-[11px] text-faint">
              {g.group}
            </div>
            {g.rows.map(({ item, index }) => (
              <div
                key={item.id}
                id={`${listId}-${index}`}
                role="option"
                aria-selected={index === active}
                data-index={index}
                className={cn(
                  'flex w-full cursor-pointer items-baseline gap-3 px-3 py-1.5 text-left hover:bg-elev',
                  index === active && 'bg-elev',
                )}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => onHover(index)}
                onClick={() => onPick(item)}
              >
                <span className="flex-none font-mono text-[12px] text-text">/{item.name}</span>
                <span className="min-w-0 truncate text-[12px] text-muted">{item.description}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
