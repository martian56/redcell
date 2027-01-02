import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ChatAttachment } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const att = {
    fileId: 'f-voice', filename: 'voice-message.webm', contentType: 'audio/webm', size: 10, kind: 'audio', voice: true,
  };
  const api = {
    files: { attach: vi.fn(async () => ({ ...att })) },
    chat: { transcribe: vi.fn(async () => ({ text: 'scan the admin panel', model: 'openai/whisper-1', costUsd: 0.001 })) },
  };
  return { api, att };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useToasts } from '@/components/ui/toast';
import { MicButton, VoiceBar, VoiceStatus, canRecord, clock, useVoiceMessage } from './voice';

class FakeRecorder {
  static instances: FakeRecorder[] = [];
  static isTypeSupported = (t: string) => t === 'audio/webm';
  state: 'inactive' | 'recording' = 'inactive';
  mimeType = 'audio/webm';
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(public stream: MediaStream) {
    FakeRecorder.instances.push(this);
  }
  start() {
    this.state = 'recording';
  }
  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob(['abc'], { type: 'audio/webm' }) });
    this.onstop?.();
  }
}

const track = { stop: vi.fn() };
const getUserMedia = vi.fn(async () => ({ getTracks: () => [track] }) as unknown as MediaStream);

function Harness({
  available = true,
  sessionId = 'ses-1',
  onSend,
}: {
  available?: boolean;
  sessionId?: string;
  onSend: (t: string, a: ChatAttachment) => void;
}) {
  const voice = useVoiceMessage({ sessionId, runId: 'run-1', onSend });
  return (
    <div>
      <VoiceStatus voice={voice} />
      <VoiceBar voice={voice} />
      <MicButton voice={voice} available={available} reason="No model you have a key for can transcribe audio." />
    </div>
  );
}

beforeEach(() => {
  FakeRecorder.instances = [];
  vi.stubGlobal('MediaRecorder', FakeRecorder);
  Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia }, configurable: true });
  h.api.files.attach.mockClear();
  h.api.chat.transcribe.mockClear();
  getUserMedia.mockClear();
  track.stop.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('voice support', () => {
  it('needs MediaRecorder, a microphone API and a secure page', () => {
    expect(canRecord()).toBe(true);
    Object.defineProperty(window, 'isSecureContext', { value: false, configurable: true });
    expect(canRecord()).toBe(false);
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
    vi.stubGlobal('MediaRecorder', undefined);
    expect(canRecord()).toBe(false);
  });

  it('formats elapsed time', () => {
    expect(clock(0)).toBe('0:00');
    expect(clock(65_400)).toBe('1:05');
  });
});

describe('voice messages', () => {
  it('is disabled and says why when no transcription model is available', () => {
    render(<Harness available={false} onSend={vi.fn()} />);
    const mic = screen.getByRole('button', { name: 'Record a voice message' });
    expect(mic).toBeDisabled();
    expect(mic).toHaveAttribute('data-tip', 'No model you have a key for can transcribe audio.');
  });

  it('records, shows the elapsed time, then uploads, transcribes and sends the transcript', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const onSend = vi.fn();
    render(<Harness onSend={onSend} />);
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    act(() => {
      vi.advanceTimersByTime(3200);
    });
    expect(screen.getByText('0:03')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(onSend).toHaveBeenCalled());
    expect(h.api.files.attach).toHaveBeenCalledWith('ses-1', expect.any(Blob), 'voice-message.webm', { voice: true });
    expect(h.api.chat.transcribe).toHaveBeenCalledWith('run-1', 'f-voice');
    const [text, att] = onSend.mock.calls[0]!;
    expect(text).toBe('scan the admin panel');
    expect(att).toMatchObject({ fileId: 'f-voice', voice: true, transcript: 'scan the admin panel',
      transcribedBy: 'openai/whisper-1' });
    expect(track.stop).toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole('status')).toBeEmptyDOMElement());
  });

  it('keeps the running clock out of what a screen reader announces', async () => {
    render(<Harness onSend={vi.fn()} />);
    const status = screen.getByRole('status');
    expect(status).toBeEmptyDOMElement();
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(status.textContent).toBe('Recording'));
    expect(screen.getByText('0:00')).toBeInTheDocument();
    h.api.chat.transcribe.mockRejectedValueOnce(Object.assign(new Error('502'), { detail: 'Try again.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(status.textContent).toBe('Transcribing your voice message'));
    await waitFor(() => expect(status.textContent).toBe('Try again.'));
  });

  it('cancels without uploading anything', async () => {
    render(<Harness onSend={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByText('Recording')).toBeNull());
    expect(h.api.files.attach).not.toHaveBeenCalled();
  });

  it('drops the recording when the session changes while recording', async () => {
    const view = render(<Harness onSend={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    view.rerender(<Harness sessionId="ses-2" onSend={vi.fn()} />);
    await waitFor(() => expect(screen.getByRole('status')).toBeEmptyDOMElement());
    expect(track.stop).toHaveBeenCalled();
    expect(h.api.files.attach).not.toHaveBeenCalled();
  });

  it('keeps the recording when transcription fails and offers to try again', async () => {
    h.api.chat.transcribe.mockRejectedValueOnce(Object.assign(new Error('502'), { detail: 'whisper-1 could not transcribe the recording. Try again.' }));
    const onSend = vi.fn();
    render(<Harness onSend={onSend} />);
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    fireEvent.click(screen.getByRole('button', { name: 'Stop and send the voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('whisper-1 could not transcribe the recording. Try again.'));
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(onSend).toHaveBeenCalled());
    expect(h.api.files.attach).toHaveBeenCalledTimes(1);
    expect(h.api.chat.transcribe).toHaveBeenCalledTimes(2);
  });

  it('can discard a failed recording', async () => {
    h.api.files.attach.mockRejectedValueOnce(Object.assign(new Error('413'), { detail: 'too large' }));
    render(<Harness onSend={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Record a voice message' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('too large'));
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(screen.getByRole('status')).toBeEmptyDOMElement();
  });

  it('records while held and sends on release', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const onSend = vi.fn();
    render(<Harness onSend={onSend} />);
    const mic = screen.getByRole('button', { name: 'Record a voice message' });
    fireEvent.pointerDown(mic);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Recording'));
    act(() => {
      vi.advanceTimersByTime(900);
    });
    fireEvent.pointerUp(screen.getByRole('button', { name: 'Stop and send the voice message' }));
    await waitFor(() => expect(onSend).toHaveBeenCalled());
  });
});

describe('while the browser asks for the microphone', () => {
  function ask() {
    const answers: { allow: () => void; deny: () => void; stop: ReturnType<typeof vi.fn> }[] = [];
    getUserMedia.mockImplementation(
      () =>
        new Promise<MediaStream>((resolve, reject) => {
          const stop = vi.fn();
          answers.push({
            allow: () => resolve({ getTracks: () => [{ stop }] } as unknown as MediaStream),
            deny: () => reject(new Error('denied')),
            stop,
          });
        }),
    );
    return answers;
  }
  const answer = (fn: () => void) => act(async () => fn());
  const mic = () => screen.getByRole('button', { name: 'Record a voice message' });

  afterEach(() => {
    getUserMedia.mockImplementation(async () => ({ getTracks: () => [track] }) as unknown as MediaStream);
    useToasts.setState({ toasts: [] });
  });

  it('does not record after the chat was closed', async () => {
    const answers = ask();
    const view = render(<Harness onSend={vi.fn()} />);
    fireEvent.click(mic());
    view.unmount();
    await answer(answers[0]!.allow);
    expect(FakeRecorder.instances).toHaveLength(0);
    expect(answers[0]!.stop).toHaveBeenCalled();
  });

  it('does not record after switching to another session', async () => {
    const answers = ask();
    const view = render(<Harness onSend={vi.fn()} />);
    fireEvent.click(mic());
    view.rerender(<Harness sessionId="ses-2" onSend={vi.fn()} />);
    await answer(answers[0]!.allow);
    expect(FakeRecorder.instances).toHaveLength(0);
    expect(answers[0]!.stop).toHaveBeenCalled();
    expect(screen.queryByText('Recording')).toBeNull();
  });

  it('does not record when a held button was released before the answer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const answers = ask();
    render(<Harness onSend={vi.fn()} />);
    fireEvent.pointerDown(mic());
    act(() => {
      vi.advanceTimersByTime(900);
    });
    fireEvent.pointerUp(mic());
    fireEvent.click(mic());
    await answer(answers[0]!.allow);
    expect(FakeRecorder.instances).toHaveLength(0);
    expect(answers[0]!.stop).toHaveBeenCalled();
  });

  it('still records after a short press', async () => {
    const answers = ask();
    render(<Harness onSend={vi.fn()} />);
    fireEvent.pointerDown(mic());
    fireEvent.pointerUp(mic());
    fireEvent.click(mic());
    await answer(answers[0]!.allow);
    expect(screen.getByRole('status')).toHaveTextContent('Recording');
  });

  it('keeps one microphone open when the button is pressed twice', async () => {
    const answers = ask();
    render(<Harness onSend={vi.fn()} />);
    fireEvent.click(mic());
    fireEvent.click(mic());
    await answer(() => answers.forEach((a) => a.allow()));
    expect(FakeRecorder.instances).toHaveLength(1);
    expect(answers[0]!.stop).toHaveBeenCalled();
    expect(answers[1]!.stop).not.toHaveBeenCalled();
  });

  it('says nothing about a refusal once the chat is closed', async () => {
    const answers = ask();
    const view = render(<Harness onSend={vi.fn()} />);
    fireEvent.click(mic());
    view.unmount();
    await answer(answers[0]!.deny);
    expect(useToasts.getState().toasts).toHaveLength(0);
  });
});
