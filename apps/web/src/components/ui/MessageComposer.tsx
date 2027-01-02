import { useEffect, useRef } from 'react';
import type { KeyboardEvent, ReactNode, RefObject, TextareaHTMLAttributes } from 'react';
import { cn } from '@/lib/cn';
import { Icon } from '@/components/ui/Icon';

export function MessageComposer({
  value,
  onChange,
  onSubmit,
  onPasteFiles,
  placeholder,
  sendDisabled,
  autoFocus,
  textareaRef,
  leftSlot,
  rightSlot,
  topSlot,
  highlight,
  onKeyDown,
  textareaProps,
  stop,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  onPasteFiles?: (files: File[]) => void;
  placeholder?: string;
  sendDisabled?: boolean;
  autoFocus?: boolean;
  textareaRef?: RefObject<HTMLTextAreaElement | null>;
  leftSlot?: ReactNode;
  rightSlot?: ReactNode;
  topSlot?: ReactNode;
  highlight?: 'orange' | null;
  onKeyDown?: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
  textareaProps?: Omit<
    TextareaHTMLAttributes<HTMLTextAreaElement>,
    'value' | 'onChange' | 'onKeyDown' | 'onPaste' | 'className' | 'placeholder' | 'rows' | 'autoFocus'
  >;
  stop?: { label: string; tip: string; busy: boolean; onStop: () => void } | null;
}) {
  const internalRef = useRef<HTMLTextAreaElement>(null);
  const ref = textareaRef ?? internalRef;

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value, ref]);

  return (
    <div
      className={cn(
        'rounded-2xl border bg-bg px-2 py-1.5 shadow-sm transition-colors',
        highlight === 'orange' ? 'border-orange-500' : 'border-border2 focus-within:border-accent',
      )}
    >
      {topSlot}
      <div className="flex items-end gap-1.5">
        {leftSlot}
        <textarea
          {...textareaProps}
          ref={ref}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            onKeyDown?.(e);
            if (e.defaultPrevented || e.nativeEvent.isComposing || e.keyCode === 229) return;
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onSubmit(); }
          }}
          rows={1}
          onPaste={(e) => {
            const pasted = Array.from(e.clipboardData.files);
            if (pasted.length && onPasteFiles) { e.preventDefault(); onPasteFiles(pasted); }
          }}
          autoFocus={autoFocus}
          placeholder={placeholder}
          className="max-h-[160px] min-h-8 flex-1 resize-none bg-transparent py-1.5 text-[14px] leading-relaxed text-text outline-none placeholder:text-faint"
        />
        {rightSlot}
        {stop ? (
        <button
          key="stop"
          type="button"
          aria-label={stop.label}
          aria-busy={stop.busy}
          onClick={(e) => {
            if (e.detail < 2) stop.onStop();
          }}
          disabled={stop.busy}
          className="relative flex h-8 w-8 flex-none items-center justify-center rounded-lg bg-elev text-text transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 phone:after:absolute phone:after:-inset-1.5 phone:after:content-['']"
          data-tip={stop.tip}
        >
          <Icon name="stop" className="h-4 w-4" />
        </button>
        ) : (
        <button
          key="send"
          type="button"
          aria-label="Send"
          onClick={onSubmit}
          disabled={sendDisabled}
          className="flex h-8 w-8 flex-none items-center justify-center rounded-lg bg-accent text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-30"
          data-tip="Send"
        >
          <Icon name="arrowUp" className="h-4 w-4" />
        </button>
        )}
      </div>
    </div>
  );
}
