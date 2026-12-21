import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { safeStorage } from '@/lib/safeStorage';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';

export const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2] as const;
export const DEFAULT_SPEED = 1;

export type SpeechItem = { id: string; load: () => Promise<Blob>; auto?: boolean };
export type ReadAloudStatus = 'loading' | 'playing';

type SpeedAudio = HTMLAudioElement & { webkitPreservesPitch?: boolean; mozPreservesPitch?: boolean };

const SILENCE = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';

export const readAloudEnv = {
  createAudio: (): HTMLAudioElement => new Audio(),
  createUrl: (blob: Blob): string => URL.createObjectURL(blob),
  revokeUrl: (url: string): void => URL.revokeObjectURL(url),
};

interface ReadAloudState {
  speed: number;
  autoRead: boolean;
  current: { id: string; status: ReadAloudStatus } | null;
  queue: SpeechItem[];
  cancelled: number;
  blocked: SpeechItem | null;
  setSpeed: (speed: number) => void;
  setAutoRead: (on: boolean) => void;
  toggle: (item: SpeechItem) => void;
  play: (item: SpeechItem) => void;
  enqueue: (item: SpeechItem) => void;
  unlock: () => void;
  stop: () => void;
  prime: () => void;
}

let shared: HTMLAudioElement | null = null;
let audio: HTMLAudioElement | null = null;
let url: string | null = null;
let primed = false;

function element(): HTMLAudioElement {
  shared ??= readAloudEnv.createAudio();
  return shared;
}

export function resetReadAloudPlayer() {
  shared = null;
  audio = null;
  url = null;
  primed = false;
}
let token = 0;
let autoErrorShown = false;

export function clampSpeed(speed: number): number {
  if (!Number.isFinite(speed)) return DEFAULT_SPEED;
  return SPEEDS.reduce((best, s) => (Math.abs(s - speed) < Math.abs(best - speed) ? s : best), DEFAULT_SPEED as number);
}

export function speedLabel(speed: number): string {
  return `${speed}x`;
}

function applySpeed(el: HTMLAudioElement, speed: number) {
  const a = el as SpeedAudio;
  a.preservesPitch = true;
  a.webkitPreservesPitch = true;
  a.mozPreservesPitch = true;
  a.defaultPlaybackRate = speed;
  a.playbackRate = speed;
}

function release() {
  if (audio) {
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
  }
  audio = null;
  if (url) readAloudEnv.revokeUrl(url);
  url = null;
}

function isBlocked(err: unknown): boolean {
  return err instanceof Error && err.name === 'NotAllowedError';
}

export const useReadAloud = create<ReadAloudState>()(
  persist(
    (set, get) => {
      const next = () => {
        const [head, ...rest] = get().queue;
        set({ queue: rest });
        if (head) start(head);
      };

      const finished = (mine: number) => {
        if (mine !== token) return;
        release();
        set({ current: null });
        next();
      };

      const failed = (mine: number, item: SpeechItem, err: unknown) => {
        if (mine !== token) return;
        release();
        set({ current: null });
        if (!item.auto || !autoErrorShown) {
          toast(errorDetail(err) ?? 'The message could not be read aloud.', 'error');
          if (item.auto) autoErrorShown = true;
        }
        next();
      };

      const begin = (mine: number, item: SpeechItem, el: HTMLAudioElement) => {
        let started: Promise<void> | undefined;
        try {
          started = el.play();
        } catch (err) {
          started = Promise.reject(err);
        }
        Promise.resolve(started).then(
          () => {
            if (mine === token) set({ current: { id: item.id, status: 'playing' } });
          },
          (err: unknown) => {
            if (mine !== token) return;
            if (isBlocked(err)) {
              set({ current: null, blocked: item });
              return;
            }
            failed(mine, item, err);
          },
        );
      };

      const start = (item: SpeechItem) => {
        release();
        const mine = ++token;
        set({ current: { id: item.id, status: 'loading' }, blocked: null });
        item.load().then(
          (blob) => {
            if (mine !== token) return;
            url = readAloudEnv.createUrl(blob);
            const el = element();
            el.src = url;
            applySpeed(el, get().speed);
            el.onended = () => finished(mine);
            el.onerror = () => failed(mine, item, new Error('The audio could not be played.'));
            audio = el;
            begin(mine, item, el);
          },
          (err: unknown) => failed(mine, item, err),
        );
      };

      return {
        speed: DEFAULT_SPEED,
        autoRead: false,
        current: null,
        queue: [],
        cancelled: 0,
        blocked: null,
        setSpeed: (speed) => {
          const s = clampSpeed(speed);
          if (audio) applySpeed(audio, s);
          set({ speed: s });
        },
        setAutoRead: (autoRead) => {
          set({ autoRead });
          if (!autoRead) set({ queue: get().queue.filter((q) => !q.auto) });
        },
        toggle: (item) => {
          const { current, blocked } = get();
          if (blocked?.id === item.id) return get().unlock();
          if (current?.id === item.id) return get().stop();
          get().prime();
          get().play(item);
        },
        prime: () => {
          if (primed || audio) return;
          primed = true;
          const el = element();
          el.src = SILENCE;
          let p: Promise<void> | undefined;
          try {
            p = el.play();
          } catch {
            primed = false;
            return;
          }
          Promise.resolve(p).then(
            () => {
              if (!audio) el.pause();
            },
            () => {
              if (!audio) primed = false;
            },
          );
        },
        play: (item) => {
          autoErrorShown = false;
          set({ queue: [] });
          start(item);
        },
        enqueue: (item) => {
          const { current, queue, blocked } = get();
          if (current?.id === item.id || blocked?.id === item.id || queue.some((q) => q.id === item.id)) return;
          if (current || blocked) set({ queue: [...queue, item] });
          else start(item);
        },
        unlock: () => {
          const { blocked } = get();
          if (!blocked) return;
          if (audio) {
            const mine = token;
            set({ blocked: null, current: { id: blocked.id, status: 'loading' } });
            begin(mine, blocked, audio);
          } else {
            start(blocked);
          }
        },
        stop: () => {
          token++;
          release();
          set((s) => ({ current: null, queue: [], blocked: null, cancelled: s.cancelled + 1 }));
        },
      };
    },
    {
      name: 'redcell.read-aloud',
      storage: createJSONStorage(() => safeStorage(() => localStorage)),
      partialize: (s) => ({ speed: s.speed, autoRead: s.autoRead }),
      merge: (persisted, current) => {
        const p = (persisted ?? {}) as Partial<ReadAloudState>;
        return {
          ...current,
          speed: clampSpeed(typeof p.speed === 'number' ? p.speed : DEFAULT_SPEED),
          autoRead: p.autoRead === true,
        };
      },
    },
  ),
);
