import { describe, expect, it } from 'vitest';
import { encodeWav } from './wav';

function readAscii(view: DataView, offset: number, length: number): string {
  let out = '';
  for (let i = 0; i < length; i++) {
    out += String.fromCharCode(view.getUint8(offset + i));
  }
  return out;
}

async function readWav(blob: Blob): Promise<{ bytes: Uint8Array; view: DataView }> {
  const buffer = await blob.arrayBuffer();
  return { bytes: new Uint8Array(buffer), view: new DataView(buffer) };
}

describe('encodeWav', () => {
  it('writes a mono 16-bit PCM RIFF/WAVE header with the default 16 kHz sample rate', async () => {
    const samples = new Float32Array([0, 0.5, -0.5]);
    const blob = encodeWav(samples);
    const { bytes, view } = await readWav(blob);

    expect(blob.type).toBe('audio/wav');
    expect(blob.size).toBe(50);
    expect(bytes.byteLength).toBe(50);
    expect(readAscii(view, 0, 4)).toBe('RIFF');
    expect(view.getUint32(4, true)).toBe(42);
    expect(readAscii(view, 8, 4)).toBe('WAVE');
    expect(readAscii(view, 12, 4)).toBe('fmt ');
    expect(view.getUint32(16, true)).toBe(16);
    expect(view.getUint16(20, true)).toBe(1);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint32(28, true)).toBe(32000);
    expect(view.getUint16(32, true)).toBe(2);
    expect(view.getUint16(34, true)).toBe(16);
    expect(readAscii(view, 36, 4)).toBe('data');
    expect(view.getUint32(40, true)).toBe(6);
  });

  it('writes a custom sample rate and matching byte rate in the header', async () => {
    const blob = encodeWav(new Float32Array([0, 0]), 44100);
    const { bytes, view } = await readWav(blob);

    expect(blob.size).toBe(48);
    expect(bytes.byteLength).toBe(48);
    expect(view.getUint32(4, true)).toBe(40);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(24, true)).toBe(44100);
    expect(view.getUint32(28, true)).toBe(88200);
    expect(view.getUint16(32, true)).toBe(2);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getUint32(40, true)).toBe(4);
  });

  it('encodes empty input as a 44-byte header with zero data length', async () => {
    const blob = encodeWav(new Float32Array(0));
    const { bytes, view } = await readWav(blob);

    expect(blob.type).toBe('audio/wav');
    expect(blob.size).toBe(44);
    expect(bytes.byteLength).toBe(44);
    expect(readAscii(view, 0, 4)).toBe('RIFF');
    expect(view.getUint32(4, true)).toBe(36);
    expect(readAscii(view, 8, 4)).toBe('WAVE');
    expect(readAscii(view, 12, 4)).toBe('fmt ');
    expect(view.getUint32(16, true)).toBe(16);
    expect(readAscii(view, 36, 4)).toBe('data');
    expect(view.getUint32(40, true)).toBe(0);
  });

  it('converts float samples to little-endian signed 16-bit PCM bytes', async () => {
    const blob = encodeWav(new Float32Array([0, -0, 0.5, -0.5, 1, -1]));
    const { bytes, view } = await readWav(blob);

    expect(view.getInt16(44, true)).toBe(0);
    expect(view.getInt16(46, true)).toBe(0);
    expect(view.getInt16(48, true)).toBe(16383);
    expect(view.getInt16(50, true)).toBe(-16384);
    expect(view.getInt16(52, true)).toBe(32767);
    expect(view.getInt16(54, true)).toBe(-32768);
    expect(Array.from(bytes.slice(44))).toEqual([
      0x00, 0x00,
      0x00, 0x00,
      0xff, 0x3f,
      0x00, 0xc0,
      0xff, 0x7f,
      0x00, 0x80,
    ]);
  });

  it('clamps samples above 1 and below -1 to 32767 and -32768', async () => {
    const blob = encodeWav(
      new Float32Array([1.01, 2.5, Number.POSITIVE_INFINITY, -1.01, -2.5, Number.NEGATIVE_INFINITY]),
    );
    const { bytes, view } = await readWav(blob);

    expect(view.getInt16(44, true)).toBe(32767);
    expect(view.getInt16(46, true)).toBe(32767);
    expect(view.getInt16(48, true)).toBe(32767);
    expect(view.getInt16(50, true)).toBe(-32768);
    expect(view.getInt16(52, true)).toBe(-32768);
    expect(view.getInt16(54, true)).toBe(-32768);
    expect(Array.from(bytes.slice(44))).toEqual([
      0xff, 0x7f,
      0xff, 0x7f,
      0xff, 0x7f,
      0x00, 0x80,
      0x00, 0x80,
      0x00, 0x80,
    ]);
  });
});
