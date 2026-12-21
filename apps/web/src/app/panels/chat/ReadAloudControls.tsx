import { cn } from '@/lib/cn';
import { Icon } from '@/components/ui/Icon';
import { Switch } from '@/components/ui/Switch';
import { SPEEDS, speedLabel, useReadAloud } from '@/store/readAloud';

export function nextSpeed(speed: number): number {
  const i = SPEEDS.findIndex((s) => s === speed);
  return SPEEDS[(i + 1) % SPEEDS.length] ?? 1;
}

export function SpeedPicker({ className }: { className?: string }) {
  const speed = useReadAloud((s) => s.speed);
  const setSpeed = useReadAloud((s) => s.setSpeed);
  return (
    <div className={cn('seg flex-wrap', className)} role="radiogroup" aria-label="Reading speed">
      {SPEEDS.map((s) => (
        <button
          type="button"
          key={s}
          role="radio"
          aria-checked={s === speed}
          className={s === speed ? 'on' : ''}
          onClick={() => setSpeed(s)}
        >
          {speedLabel(s)}
        </button>
      ))}
    </div>
  );
}

export function ReadAloudPrefs() {
  return (
    <div className="formrow flex-wrap">
      <div className="min-w-0">
        <div className="ft">Reading speed</div>
        <div className="fd">How fast messages are read aloud. Changes apply right away.</div>
      </div>
      <SpeedPicker />
    </div>
  );
}

export function AutoReadPref() {
  const autoRead = useReadAloud((s) => s.autoRead);
  const setAutoRead = useReadAloud((s) => s.setAutoRead);
  return (
    <div className="formrow">
      <div className="min-w-0">
        <div className="ft">Read new replies aloud</div>
        <div className="fd">
          Reads each new reply from the agent as it arrives, while the session is open. Needs a read aloud model.
        </div>
      </div>
      <Switch checked={autoRead} onChange={setAutoRead} label="Read new replies aloud" />
    </div>
  );
}

export function ReadAloudCard() {
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-h">
        <h3>Read aloud</h3>
        <span className="cs">· saved in this browser</span>
      </div>
      <div className="card-b">
        <ReadAloudPrefs />
        <AutoReadPref />
      </div>
    </div>
  );
}

export function ReadAloudBar() {
  const current = useReadAloud((s) => s.current);
  const blocked = useReadAloud((s) => s.blocked);
  const queued = useReadAloud((s) => s.queue.length);
  const speed = useReadAloud((s) => s.speed);
  const setSpeed = useReadAloud((s) => s.setSpeed);
  const unlock = useReadAloud((s) => s.unlock);
  const stop = useReadAloud((s) => s.stop);
  if (!current && !blocked) return null;
  const chip =
    'flex h-7 flex-none items-center gap-1.5 rounded-full border border-border px-2.5 text-[12px] transition-colors';
  return (
    <div className="mb-2 flex flex-wrap items-center justify-center gap-2" data-testid="read-aloud-bar">
      {blocked ? (
        <button
          type="button"
          className={cn(chip, 'border-accent bg-accent-dim text-accent')}
          onClick={unlock}
        >
          <Icon name="speaker" size={13} />
          Tap to enable sound
        </button>
      ) : (
        <span className="flex items-center gap-1.5 text-[12px] text-muted" aria-live="polite">
          <Icon name="speaker" size={13} className="text-accent" />
          {current?.status === 'loading' ? 'Getting the audio' : 'Reading aloud'}
          {queued > 0 ? <span className="text-faint">· {queued} more</span> : null}
        </span>
      )}
      <button
        type="button"
        className={cn(chip, 'font-mono text-muted hover:bg-elev hover:text-text')}
        aria-label={`Reading speed ${speedLabel(speed)}. Change speed`}
        data-tip="Change reading speed"
        onClick={() => setSpeed(nextSpeed(speed))}
      >
        {speedLabel(speed)}
      </button>
      <button
        type="button"
        className={cn(chip, 'text-muted hover:bg-elev hover:text-text')}
        onClick={stop}
      >
        <Icon name="close" size={11} />
        Stop
      </button>
    </div>
  );
}
