import { lazy, memo, Suspense } from 'react';
import { cn } from '@/lib/cn';
import type { MarkdownImage } from './MarkdownBody';

const MarkdownBody = lazy(() => import('./MarkdownBody'));

export type { MarkdownImage };

// Renders LLM markdown (GFM). Styling lives under the `.md` scope in global.css.
// The markdown libraries are code-split; until they load, the raw text is shown.
export const Markdown = memo(function Markdown({
  children,
  className,
  images,
}: {
  children: string;
  className?: string;
  images?: Record<string, MarkdownImage>;
}) {
  return (
    <div className={cn('md', className)}>
      <Suspense fallback={<div className="whitespace-pre-wrap">{children}</div>}>
        <MarkdownBody images={images}>{children}</MarkdownBody>
      </Suspense>
    </div>
  );
});
