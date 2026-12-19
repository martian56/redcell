import { useState } from 'react';
import type { ChatAttachment, FileMeta } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { useApi } from '@/lib/api';
import { Dialog } from '@/components/ui/Dialog';
import { Icon } from '@/components/ui/Icon';
import { Spinner } from '@/components/ui/primitives';
import { useModelFacts } from '@/features/hooks';
import { modelMetaText } from '@/lib/modelMeta';

const RASTER = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp']);

export function formatBytes(n: number): string {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function fileKind(name: string, contentType?: string): string {
  const ext = name.includes('.') ? name.split('.').pop() : '';
  if (ext && ext.length <= 5) return ext.toUpperCase();
  return contentType?.startsWith('image/') ? 'Image' : 'File';
}

export function attachmentKind(att: ChatAttachment): 'image' | 'audio' | 'video' | 'file' {
  if (att.kind) return att.kind;
  if (RASTER.has(att.contentType)) return 'image';
  if (att.contentType?.startsWith('audio/')) return 'audio';
  if (att.contentType?.startsWith('video/')) return 'video';
  return 'file';
}

export function showsInline(att: ChatAttachment): boolean {
  return attachmentKind(att) === 'image' && att.inline !== false && RASTER.has(att.contentType);
}

export function fromFile(f: FileMeta): ChatAttachment {
  const raster = RASTER.has(f.contentType);
  return {
    fileId: f.id,
    filename: f.filename,
    contentType: f.contentType,
    size: f.size,
    kind: raster ? 'image' : 'file',
    inline: raster,
  };
}

const MARKDOWN_IMAGE = /!\[[^\]]*\]\(attachment:([^)\s]+)\)/g;

export function referencedIds(text: string): Set<string> {
  return new Set([...text.matchAll(MARKDOWN_IMAGE)].map((m) => m[1]!));
}

export function FileRow({
  name,
  kind,
  size,
  thumb,
  href,
  note,
  error,
  busy,
  onRemove,
}: {
  name: string;
  kind: string;
  size: number;
  thumb?: string;
  href?: string;
  note?: string;
  error?: string;
  busy?: boolean;
  onRemove?: () => void;
}) {
  const body = (
    <>
      <span className="grid h-9 w-9 flex-none place-items-center overflow-hidden rounded-lg bg-elev text-muted">
        {busy ? (
          <Spinner className="h-3.5 w-3.5" />
        ) : thumb ? (
          <img src={thumb} alt="" className="h-full w-full object-cover" />
        ) : (
          <Icon name="file" size={16} />
        )}
      </span>
      <span className="min-w-0 flex-1 text-left">
        <span className="block truncate text-[13px] leading-tight text-text">{name}</span>
        <span className={cn('mt-0.5 flex gap-2 text-[11px] leading-tight', error ? 'text-crit' : 'text-faint')}>
          {error ? (
            <span className="truncate">{error}</span>
          ) : (
            <>
              <span>{kind}</span>
              <span>{note ?? formatBytes(size)}</span>
            </>
          )}
        </span>
      </span>
    </>
  );
  const cls = 'flex w-56 max-w-full items-center gap-2.5 rounded-xl border border-border bg-panel2 p-2 transition-colors';
  if (href) {
    return (
      <a href={href} download={name} className={cn(cls, 'hover:bg-elev')} aria-label={`Download ${name}`}>
        {body}
        <Icon name="download" size={14} className="flex-none text-faint" />
      </a>
    );
  }
  return (
    <div className={cls}>
      {body}
      {onRemove ? (
        <button
          type="button"
          aria-label={`Remove ${name}`}
          className="grid h-6 w-6 flex-none place-items-center rounded-md text-faint hover:bg-elev hover:text-text"
          onClick={onRemove}
        >
          <Icon name="close" size={12} />
        </button>
      ) : null}
    </div>
  );
}

export function ImageThumb({
  att,
  onOpen,
  large,
}: {
  att: ChatAttachment;
  onOpen: (att: ChatAttachment) => void;
  large?: boolean;
}) {
  const api = useApi();
  const [broken, setBroken] = useState(false);
  if (broken) {
    return (
      <FileRow name={att.filename} kind={fileKind(att.filename, att.contentType)} size={att.size}
        href={api.files.downloadUrl(att.fileId)} />
    );
  }
  return (
    <button
      type="button"
      aria-label={`Open ${att.filename}`}
      className={cn(
        'block overflow-hidden rounded-xl border border-border bg-panel2 transition-colors hover:border-border2',
        large ? 'max-w-full' : 'max-w-[240px]',
      )}
      onClick={() => onOpen(att)}
    >
      <img
        src={api.files.thumbUrl(att.fileId)}
        alt={att.filename}
        loading="lazy"
        onError={() => setBroken(true)}
        className={cn('block w-auto object-contain', large ? 'max-h-72 max-w-full' : 'max-h-44 max-w-[240px]')}
      />
    </button>
  );
}

export function Lightbox({ att, onClose }: { att: ChatAttachment | null; onClose: () => void }) {
  const api = useApi();
  const [fit, setFit] = useState(true);
  const [broken, setBroken] = useState<string | null>(null);
  if (!att) return null;
  const failed = broken === att.fileId;
  return (
    <Dialog
      open
      onClose={onClose}
      title={att.filename}
      width={1040}
      footer={
        <>
          <button type="button" className="btn" onClick={() => setFit((f) => !f)}>
            {fit ? 'Actual size' : 'Fit to window'}
          </button>
          <a className="btn pri" href={api.files.downloadUrl(att.fileId)} download={att.filename}>
            Download
          </a>
        </>
      }
    >
      {failed ? (
        <div className="flex flex-col items-start gap-2">
          <p className="text-[12.5px] text-muted">This image cannot be shown here. Download it instead.</p>
          <FileRow name={att.filename} kind={fileKind(att.filename, att.contentType)} size={att.size}
            href={api.files.downloadUrl(att.fileId)} />
        </div>
      ) : (
      <div className={cn('grid place-items-center', fit ? 'max-h-[70vh]' : 'max-h-[70vh] overflow-auto')}>
        <img
          src={api.files.viewUrl(att.fileId)}
          alt={att.filename}
          onClick={() => setFit((f) => !f)}
          onError={() => setBroken(att.fileId)}
          className={cn(
            'block rounded-lg',
            fit ? 'max-h-[70vh] max-w-full cursor-zoom-in object-contain' : 'max-w-none cursor-zoom-out',
          )}
        />
      </div>
      )}
    </Dialog>
  );
}

function HelperReading({ att }: { att: ChatAttachment }) {
  const [open, setOpen] = useState(false);
  const [byProvider, ...rest] = (att.derivedBy ?? '').split('/');
  const facts = useModelFacts(byProvider, rest.join('/'));
  if (!att.derivedText) return null;
  const by = att.derivedBy?.split('/').pop() ?? 'a helper model';
  return (
    <div className="max-w-[min(100%,28rem)]">
      <button
        type="button"
        aria-expanded={open}
        data-tip={facts ? `${att.derivedBy}: ${modelMetaText(facts)}` : undefined}
        className="text-[11px] text-faint transition-colors hover:text-text"
        onClick={() => setOpen((o) => !o)}
      >
        {open ? 'Hide' : 'Read by'} {by}
      </button>
      {open ? (
        <div className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded-xl border border-border bg-panel2 px-3 py-2 text-[12px] leading-relaxed text-muted">
          {att.derivedText}
        </div>
      ) : null}
    </div>
  );
}

function VoiceNote({ att }: { att: ChatAttachment }) {
  const api = useApi();
  const [broken, setBroken] = useState(false);
  if (broken) {
    return (
      <FileRow name={att.filename} kind={fileKind(att.filename, att.contentType)} size={att.size}
        href={api.files.downloadUrl(att.fileId)} />
    );
  }
  return (
    <audio
      onError={() => setBroken(true)}
      controls
      preload="none"
      src={api.files.viewUrl(att.fileId)}
      aria-label={att.voice ? 'Voice message' : att.filename}
      className="h-9 w-64 max-w-full"
    />
  );
}

export function MessageAttachments({
  attachments,
  mine,
  hidden,
  onOpen,
}: {
  attachments: ChatAttachment[];
  mine: boolean;
  hidden?: Set<string>;
  onOpen: (att: ChatAttachment) => void;
}) {
  const api = useApi();
  const shown = attachments.filter((a) => !hidden?.has(a.fileId));
  if (!shown.length) return null;
  const images = shown.filter(showsInline);
  const audio = shown.filter((a) => attachmentKind(a) === 'audio' && a.inline !== false);
  const rest = shown.filter((a) => !images.includes(a) && !audio.includes(a));
  return (
    <div className={cn('mb-2 flex flex-col gap-2', mine ? 'items-end' : 'items-start')}>
      {images.length ? (
        <div className={cn('flex flex-wrap gap-2', mine && 'justify-end')}>
          {images.map((att) => (
            <div key={att.fileId} className={cn('flex flex-col gap-1', mine ? 'items-end' : 'items-start')}>
              <ImageThumb att={att} onOpen={onOpen} large={!mine && images.length === 1} />
              {mine ? <HelperReading att={att} /> : null}
            </div>
          ))}
        </div>
      ) : null}
      {audio.map((att) => (
        <div key={att.fileId} className={cn('flex flex-col gap-1', mine ? 'items-end' : 'items-start')}>
          <VoiceNote att={att} />
          {mine && !att.voice ? <HelperReading att={att} /> : null}
        </div>
      ))}
      {rest.length ? (
        <div className={cn('flex flex-wrap gap-2', mine && 'justify-end')}>
          {rest.map((att) => (
            <div key={att.fileId} className={cn('flex flex-col gap-1', mine ? 'items-end' : 'items-start')}>
              <FileRow
                name={att.filename}
                kind={fileKind(att.filename, att.contentType)}
                size={att.size}
                href={api.files.downloadUrl(att.fileId)}
              />
              {mine ? <HelperReading att={att} /> : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function PendingRows({
  files,
  onRemove,
}: {
  files: { id: string; file: File; status: string; error?: string; preview?: string }[];
  onRemove: (id: string) => void;
}) {
  return (
    <>
      {files.map((pf) => (
        <FileRow
          key={pf.id}
          name={pf.file.name}
          kind={fileKind(pf.file.name, pf.file.type)}
          size={pf.file.size}
          thumb={pf.preview}
          busy={pf.status === 'uploading'}
          error={pf.status === 'error' ? pf.error : undefined}
          onRemove={() => onRemove(pf.id)}
        />
      ))}
    </>
  );
}
