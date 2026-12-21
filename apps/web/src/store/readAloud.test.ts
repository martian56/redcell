import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useToasts } from '@/components/ui/toast';
import { clampSpeed, readAloudEnv, resetReadAloudPlayer, useReadAloud, type SpeechItem } from './readAloud';

type FakeAudio = {
  src: string;
  playbackRate: number;
  defaultPlaybackRate: number;
  preservesPitch: boolean;
  paused: boolean;
  onended: (() => void) | null;
  onerror: (() => void) | null;
  play: ReturnType<typeof vi.fn>;
  pause: () => void;
};

let made: FakeAudio[] = [];
let playImpl: () => Promise<void> = () => Promise.resolve();
const original = { ...readAloudEnv };

function fakeAudio(): FakeAudio {
  const a: FakeAudio = {
    src: '',
    playbackRate: 1,
    defaultPlaybackRate: 1,
    preservesPitch: false,
    paused: true,
    onended: null,
    onerror: null,
    play: vi.fn(() => {
      a.paused = false;
      return playImpl();
    }),
    pause: () => {
      a.paused = true;
    },
  };
  made.push(a);
  return a;
}

const flush = () => new Promise((r) => setTimeout(r, 0));
const item = (id: string, auto = false): SpeechItem => ({ id, auto, load: () => Promise.resolve(new Blob([id])) });
const state = () => useReadAloud.getState();

beforeEach(() => {
  made = [];
  playImpl = () => Promise.resolve();
  resetReadAloudPlayer();
  readAloudEnv.createAudio = () => fakeAudio() as unknown as HTMLAudioElement;
  readAloudEnv.createUrl = (b) => `blob:${(b as Blob).size}-${made.length}`;
  readAloudEnv.revokeUrl = () => undefined;
  useToasts.setState({ toasts: [] });
});

afterEach(() => {
  state().stop();
  useReadAloud.setState({ speed: 1, autoRead: false });
  Object.assign(readAloudEnv, original);
});

describe('read aloud player', () => {
  it('plays a message and reports loading then playing', async () => {
    state().play(item('m1'));
    expect(state().current).toEqual({ id: 'm1', status: 'loading' });
    await flush();
    expect(state().current).toEqual({ id: 'm1', status: 'playing' });
    expect(made[0]!.play).toHaveBeenCalledTimes(1);
  });

  it('toggling the playing message stops it', async () => {
    state().toggle(item('m1'));
    await flush();
    state().toggle(item('m1'));
    expect(state().current).toBeNull();
    expect(made[0]!.paused).toBe(true);
  });

  it('queues automatic messages so two never overlap', async () => {
    state().enqueue(item('a', true));
    state().enqueue(item('b', true));
    state().enqueue(item('b', true));
    await flush();
    expect(state().current?.id).toBe('a');
    expect(state().queue.map((q) => q.id)).toEqual(['b']);
    expect(made[0]!.play).toHaveBeenCalledTimes(1);
    made[0]!.onended?.();
    await flush();
    expect(state().current).toEqual({ id: 'b', status: 'playing' });
    expect(made[0]!.play).toHaveBeenCalledTimes(2);
    made[0]!.onended?.();
    expect(state().current).toBeNull();
  });

  it('counts each stop so held replies elsewhere can be dropped too', () => {
    const before = state().cancelled;
    state().stop();
    state().stop();
    expect(state().cancelled).toBe(before + 2);
  });

  it('stop cancels the current message and the queue', async () => {
    state().enqueue(item('a', true));
    state().enqueue(item('b', true));
    await flush();
    state().stop();
    expect(state().current).toBeNull();
    expect(state().queue).toEqual([]);
    expect(made[0]!.paused).toBe(true);
    await flush();
    expect(made[0]!.play).toHaveBeenCalledTimes(1);
  });

  it('a manual play replaces whatever was queued', async () => {
    state().enqueue(item('a', true));
    state().enqueue(item('b', true));
    await flush();
    state().play(item('c'));
    await flush();
    expect(state().current?.id).toBe('c');
    expect(state().queue).toEqual([]);
  });

  it('ignores audio that arrives after it was stopped', async () => {
    let resolve: (b: Blob) => void = () => undefined;
    state().play({ id: 'slow', load: () => new Promise<Blob>((r) => (resolve = r)) });
    state().stop();
    resolve(new Blob(['x']));
    await flush();
    expect(made).toHaveLength(0);
    expect(state().current).toBeNull();
  });

  it('waits for a tap when the browser blocks playback, then plays on unlock', async () => {
    playImpl = () => Promise.reject(Object.assign(new Error('blocked'), { name: 'NotAllowedError' }));
    state().enqueue(item('a', true));
    state().enqueue(item('b', true));
    await flush();
    expect(state().current).toBeNull();
    expect(state().blocked?.id).toBe('a');
    expect(state().queue.map((q) => q.id)).toEqual(['b']);
    expect(useToasts.getState().toasts).toHaveLength(0);
    playImpl = () => Promise.resolve();
    state().unlock();
    await flush();
    expect(state().blocked).toBeNull();
    expect(state().current).toEqual({ id: 'a', status: 'playing' });
    expect(made).toHaveLength(1);
  });

  it('shows one error for a failed automatic message and moves on', async () => {
    const bad: SpeechItem = { id: 'bad', auto: true, load: () => Promise.reject(new Error('nope')) };
    const bad2: SpeechItem = { id: 'bad2', auto: true, load: () => Promise.reject(new Error('nope')) };
    state().enqueue(item('a', true));
    state().enqueue(bad);
    state().enqueue(bad2);
    state().enqueue(item('c', true));
    await flush();
    made[0]!.onended?.();
    await flush();
    await flush();
    await flush();
    expect(state().current?.id).toBe('c');
    expect(useToasts.getState().toasts).toHaveLength(1);
  });
});

describe('unlocking audio on a tap', () => {
  it('reuses one audio element and primes it inside the tap', async () => {
    state().toggle(item('m1'));
    expect(made).toHaveLength(1);
    expect(made[0]!.play).toHaveBeenCalledTimes(1);
    expect(made[0]!.src).toMatch(/^data:audio\/wav/);
    await flush();
    expect(made[0]!.src).toMatch(/^blob:/);
    expect(state().current).toEqual({ id: 'm1', status: 'playing' });
    state().toggle(item('m2'));
    await flush();
    expect(made).toHaveLength(1);
    expect(state().current?.id).toBe('m2');
  });
});

describe('when the browser cannot store settings', () => {
  it('still stops, plays and changes speed', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    try {
      expect(() => state().play(item('m1'))).not.toThrow();
      await flush();
      expect(() => state().setSpeed(1.5)).not.toThrow();
      expect(state().speed).toBe(1.5);
      expect(() => state().stop()).not.toThrow();
      expect(state().current).toBeNull();
      expect(setItem).toHaveBeenCalled();
    } finally {
      setItem.mockRestore();
    }
  });
});

describe('reading speed', () => {
  it('defaults to normal speed', () => {
    expect(state().speed).toBe(1);
  });

  it('applies the speed with the pitch kept when audio starts', async () => {
    state().setSpeed(1.5);
    state().play(item('m1'));
    await flush();
    expect(made[0]!.playbackRate).toBe(1.5);
    expect(made[0]!.defaultPlaybackRate).toBe(1.5);
    expect(made[0]!.preservesPitch).toBe(true);
  });

  it('changes the speed of audio that is already playing', async () => {
    state().play(item('m1'));
    await flush();
    state().setSpeed(2);
    expect(made[0]!.playbackRate).toBe(2);
  });

  it('snaps to the offered steps and saves in this browser', () => {
    state().setSpeed(1.6);
    expect(state().speed).toBe(1.5);
    expect(JSON.parse(localStorage.getItem('redcell.read-aloud') ?? '{}').state.speed).toBe(1.5);
    expect(clampSpeed(9)).toBe(2);
    expect(clampSpeed(Number.NaN)).toBe(1);
  });
});
