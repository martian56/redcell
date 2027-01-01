import { useEffect, useState } from 'react';
import { Icon } from './Icon';
import { toast } from './toast';

/** Copies `text` as it is. The icon turns into a check for a moment. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const [copies, setCopies] = useState(0);
  const copied = copies > 0;

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopies(0), 1500);
    return () => clearTimeout(timer);
  }, [copies, copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopies((n) => n + 1);
    } catch {
      setCopies(0);
      toast('Could not copy to clipboard', 'error');
    }
  };

  return (
    <button
      type="button"
      aria-label={copied ? 'Copied' : label}
      data-tip={label}
      className="inline-flex h-6 w-6 flex-none items-center justify-center rounded text-faint transition-colors hover:bg-elev hover:text-text phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)]"
      onClick={() => void copy()}
    >
      <Icon name={copied ? 'check' : 'copy'} className={copied ? 'h-3.5 w-3.5 text-accent' : 'h-3.5 w-3.5'} />
    </button>
  );
}
