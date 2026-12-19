import { useEffect, useRef } from 'react';
import { acquireTerminal, setTerminalInput } from '@/lib/terminals';

export function Terminal({
  shellId,
  prompt = 'operator@kali',
  buffer,
  closed = false,
}: {
  shellId: string;
  prompt?: string;
  buffer?: string;
  closed?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const bufferRef = useRef(buffer);
  bufferRef.current = buffer;

  useEffect(() => {
    const host = ref.current;
    if (!host) return;
    const { el, fit } = acquireTerminal(shellId, prompt, bufferRef.current);
    host.appendChild(el);

    const refit = () => {
      if (host.clientWidth > 0 && host.clientHeight > 0) fit.fit();
    };
    const raf = requestAnimationFrame(refit);
    const ro = new ResizeObserver(refit);
    ro.observe(host);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      if (el.parentNode === host) host.removeChild(el);
    };
  }, [shellId, prompt]);

  useEffect(() => {
    setTerminalInput(shellId, !closed);
  }, [shellId, closed]);

  return <div ref={ref} className="h-full w-full bg-black p-1.5" />;
}
