import { lazy, Suspense } from 'react';
import { cn } from '@/lib/cn';

const MarkdownBody = lazy(() => import('./MarkdownBody'));

// Renders LLM markdown (GFM). Styling lives under the `.md` scope in global.css.
// The markdown libraries are code-split; until they load, the raw text is shown.
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn('md', className)}>
      <Suspense fallback={<div className="whitespace-pre-wrap">{children}</div>}>
        <MarkdownBody>{children}</MarkdownBody>
      </Suspense>
    </div>
  );
}
