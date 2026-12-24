import { cn } from '@/lib/cn';
import { Icon } from './Icon';

export function Checkbox({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'grid h-4 w-4 flex-none place-items-center rounded-[4px] border disabled:opacity-50',
        checked ? 'border-accent bg-accent text-accent-fg' : 'border-border2 bg-bg',
      )}
    >
      {checked ? <Icon name="check" size={11} /> : null}
    </button>
  );
}
