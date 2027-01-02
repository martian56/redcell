import { useCallback, useEffect, useRef, useState } from 'react';
import type { ChatAttachment } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { useApi } from '@/lib/api';
import { errorDetail } from '@/lib/errors';
import { toWav } from '@/lib/wav';
import { Icon } from '@/components/ui/Icon';
import { Spinner } from '@/components/ui/primitives';
import { toast } from '@/components/ui/toast';

export const MAX_RECORDING_MS = 10 * 60 * 1000;
const HOLD_MS = 450;
const TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];

export function canRecord(): boolean {
  if (typeof window === 'undefined' || !window.isSecureContext) return false;
  if (typeof MediaRecorder === 'undefined') return false;
  return typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia;
}

function pickType(): string | undefined {
  const check = (MediaRecorder as unknown as { isTypeSupported?: (t: string) => boolean }).isTypeSupported;
  return check ? TYPES.find((t) => check.call(MediaRecorder, t)) : undefined;
}

function extension(type: string): string {
  if (type.includes('wav')) return 'wav';
  if (type.includes('mp4')) return 'm4a';
  if (type.includes('ogg')) return 'ogg';
  return 'webm';
}

export function clock(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export type VoiceState = 'idle' | 'recording' | 'working' | 'failed';

export function useVoiceMessage({
  sessionId,
  runId,
  onSend,
}: {
  sessionId: string | null;
  runId: string | null;
  onSend: (text: string, att: ChatAttachment) => Promise<void> | void;
}) {
  const api = useApi();
  const [state, setState] = useState<VoiceState>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const chunks = useRef<Blob[]>([]);
  const started = useRef(0);
  const cancelled = useRef(false);
  const request = useRef(0);
  const kept = useRef<{ blob: Blob; durationMs: number; att?: ChatAttachment } | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const release = useCallback(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
  }, []);

  useEffect(() => () => {
    cancelled.current = true;
    if (recorder.current?.state === 'recording') recorder.current.stop();
    release();
  }, [release]);

  useEffect(() => () => {
    request.current += 1;
  }, [sessionId, runId]);

  useEffect(() => () => {
    if (recorder.current?.state !== 'recording') return;
    cancelled.current = true;
    recorder.current.stop();
  }, [sessionId]);

  const finish = useCallback(async () => {
    const take = kept.current;
    if (!take || !sessionId || !runId) return;
    setState('working');
    setError(null);
    try {
      if (!take.att) {
        const wav = await toWav(take.blob);
        const file = wav ?? take.blob;
        const name = `voice-message.${extension(file.type || 'audio/webm')}`;
        take.att = await api.files.attach(sessionId, file, name, { voice: true });
      }
      const said = await api.chat.transcribe(runId, take.att.fileId);
      const text = said.text.trim();
      if (!text) throw Object.assign(new Error('empty'), { detail: 'Nothing was heard in the recording.' });
      await onSend(text, {
        ...take.att,
        voice: true,
        transcript: text,
        transcribedBy: said.model,
        durationMs: take.durationMs,
      });
      kept.current = null;
      setState('idle');
    } catch (err) {
      setError(errorDetail(err) ?? 'The recording could not be transcribed.');
      setState('failed');
    }
  }, [api, onSend, runId, sessionId]);

  const start = useCallback(async () => {
    if (state !== 'idle' || !canRecord()) return;
    const mine = ++request.current;
    let media: MediaStream;
    try {
      media = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      if (request.current !== mine) return;
      toast('Microphone access was blocked. Allow it for this site to record.', 'error');
      return;
    }
    if (request.current !== mine) {
      media.getTracks().forEach((t) => t.stop());
      return;
    }
    const type = pickType();
    const rec = type ? new MediaRecorder(media, { mimeType: type }) : new MediaRecorder(media);
    stream.current = media;
    recorder.current = rec;
    chunks.current = [];
    cancelled.current = false;
    rec.ondataavailable = (e: BlobEvent) => {
      if (e.data && e.data.size) chunks.current.push(e.data);
    };
    rec.onstop = () => {
      const durationMs = Date.now() - started.current;
      release();
      if (cancelled.current) {
        setState('idle');
        return;
      }
      const blob = new Blob(chunks.current, { type: rec.mimeType || type || 'audio/webm' });
      kept.current = { blob, durationMs };
      void finish();
    };
    started.current = Date.now();
    setElapsed(0);
    setState('recording');
    rec.start(250);
    timer.current = setInterval(() => {
      const ms = Date.now() - started.current;
      setElapsed(ms);
      if (ms >= MAX_RECORDING_MS && recorder.current?.state === 'recording') recorder.current.stop();
    }, 250);
  }, [finish, release, state]);

  const stop = useCallback(() => {
    request.current += 1;
    if (recorder.current?.state === 'recording') recorder.current.stop();
  }, []);

  const cancel = useCallback(() => {
    cancelled.current = true;
    if (recorder.current?.state === 'recording') recorder.current.stop();
    else setState('idle');
  }, []);

  const discard = useCallback(() => {
    kept.current = null;
    setError(null);
    setState('idle');
  }, []);

  return { state, elapsed, error, start, stop, cancel, retry: finish, discard };
}

function statusText(voice: ReturnType<typeof useVoiceMessage>) {
  if (voice.state === 'idle') return '';
  if (voice.state === 'recording') return 'Recording';
  return voice.state === 'working' ? 'Transcribing your voice message' : voice.error;
}

/** Render it where it stays mounted: a status that appears with its text is often not announced. */
export function VoiceStatus({ voice }: { voice: ReturnType<typeof useVoiceMessage> }) {
  return (
    <span role="status" className="sr-only">
      {statusText(voice)}
    </span>
  );
}

export function MicButton({
  voice,
  available,
  reason,
}: {
  voice: ReturnType<typeof useVoiceMessage>;
  available: boolean;
  reason?: string;
}) {
  const pressed = useRef(0);
  const fresh = useRef(false);
  const recording = voice.state === 'recording';
  const label = recording ? 'Stop and send the voice message' : 'Record a voice message';
  const tip = available ? (recording ? 'Stop and send' : 'Voice message') : reason || 'Voice messages need a transcription model';
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={recording}
      disabled={!available || voice.state === 'working'}
      data-tip={tip}
      className={cn(
        'flex h-8 w-8 flex-none items-center justify-center rounded-lg transition-colors disabled:cursor-not-allowed disabled:opacity-40',
        recording ? 'bg-elev text-crit' : 'text-faint hover:bg-elev hover:text-text',
      )}
      onPointerDown={() => {
        if (!available || voice.state !== 'idle') return;
        pressed.current = Date.now();
        fresh.current = true;
        void voice.start();
      }}
      onPointerUp={() => {
        if (pressed.current && Date.now() - pressed.current >= HOLD_MS) voice.stop();
        pressed.current = 0;
      }}
      onClick={() => {
        if (fresh.current) {
          fresh.current = false;
          return;
        }
        if (voice.state === 'idle') void voice.start();
        else if (recording) voice.stop();
      }}
    >
      <Icon name={recording ? 'stop' : 'mic'} size={recording ? 12 : 16} />
    </button>
  );
}

export function VoiceBar({ voice }: { voice: ReturnType<typeof useVoiceMessage> }) {
  if (voice.state === 'idle') return null;
  return (
    <div className="flex flex-wrap items-center gap-2 px-1 pb-2 pt-1 text-[12.5px]">
      {voice.state === 'recording' ? (
        <span className="h-2 w-2 flex-none animate-pulse rounded-full bg-crit" />
      ) : voice.state === 'working' ? (
        <Spinner className="h-3.5 w-3.5" />
      ) : null}
      <span
        aria-hidden="true"
        className={
          voice.state === 'recording'
            ? 'text-text'
            : voice.state === 'working'
              ? 'text-muted'
              : 'min-w-0 flex-1 text-crit'
        }
      >
        {statusText(voice)}
      </span>
      {voice.state === 'recording' ? (
        <>
          <span className="font-mono text-faint">{clock(voice.elapsed)}</span>
          <span className="ml-auto flex gap-1.5">
            <button type="button" className="btn sm" onClick={voice.cancel}>
              Cancel
            </button>
            <button type="button" className="btn sm pri" onClick={voice.stop}>
              Send
            </button>
          </span>
        </>
      ) : voice.state === 'working' ? null : (
        <span className="flex gap-1.5">
          <button type="button" className="btn sm" onClick={voice.discard}>
            Discard
          </button>
          <button type="button" className="btn sm pri" onClick={() => void voice.retry()}>
            Try again
          </button>
        </span>
      )}
    </div>
  );
}
