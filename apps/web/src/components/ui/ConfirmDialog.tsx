import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Dialog } from './Dialog';

export interface Confirmation {
  title: string;
  body: ReactNode;
  action: string;
  run: () => void;
}

function ConfirmDialog({ confirmation, onClose }: { confirmation: Confirmation; onClose: () => void }) {
  const { title, body, action, run } = confirmation;
  const cancel = useRef<HTMLButtonElement>(null);
  const [opener] = useState(() => document.activeElement);
  useEffect(() => {
    cancel.current?.focus();
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [opener]);
  return createPortal(
    <Dialog
      open
      onClose={onClose}
      title={title}
      footer={
        <>
          <button ref={cancel} type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn danger"
            onClick={() => {
              onClose();
              run();
            }}
          >
            {action}
          </button>
        </>
      }
    >
      <div className="meta" style={{ lineHeight: 1.55, overflowWrap: 'anywhere' }}>
        {body}
      </div>
    </Dialog>,
    document.body,
  );
}

export function useConfirm(): [(confirmation: Confirmation) => void, ReactNode] {
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const close = useCallback(() => setConfirmation(null), []);
  return [setConfirmation, confirmation ? <ConfirmDialog confirmation={confirmation} onClose={close} /> : null];
}
