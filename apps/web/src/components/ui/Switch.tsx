import type { MouseEvent } from 'react';
import { cn } from '@/lib/cn';

export function Switch({
  checked,
  onChange,
  label,
  disabled,
  className,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={cn('toggle', checked && 'on', className)}
      onClick={(e: MouseEvent) => {
        e.stopPropagation();
        onChange(!checked);
      }}
    >
      <i />
    </button>
  );
}
