import { Children, isValidElement, useState } from 'react';
import type { ReactNode } from 'react';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { copyText } from '@/lib/clipboard';

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const child = Children.toArray(children)[0];
  const props = isValidElement(child)
    ? (child.props as { className?: string; children?: ReactNode })
    : {};
  const lang = /language-([\w+-]+)/.exec(props.className ?? '')?.[1] ?? 'text';
  const text = String(props.children ?? '').replace(/\n$/, '');
  return (
    <div className="md-code">
      <div className="md-code-h">
        <span>{lang}</span>
        <button
          type="button"
          onClick={() => {
            void copyText(text).then((ok) => {
              if (!ok) return;
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            });
          }}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre>{children}</pre>
    </div>
  );
}

export interface MarkdownImage {
  render: (alt: string) => ReactNode;
}

export function attachmentRef(src: string | undefined): string {
  const raw = (src ?? '').trim();
  return raw.startsWith('attachment:') ? raw.slice('attachment:'.length) : raw;
}

export default function MarkdownBody({
  children,
  images,
}: {
  children: string;
  images?: Record<string, MarkdownImage>;
}) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      urlTransform={(url) => (url.startsWith('attachment:') ? url : defaultUrlTransform(url))}
      components={{
        a: ({ node: _node, ...props }) => <a target="_blank" rel="noopener noreferrer" {...props} />,
        pre: ({ node: _node, children: kids }) => <CodeBlock>{kids}</CodeBlock>,
        img: ({ node: _node, src, alt }) => {
          const own = images?.[attachmentRef(typeof src === 'string' ? src : undefined)];
          if (own) return <>{own.render(alt ?? '')}</>;
          return <span className="text-faint">{alt ? `[image: ${alt}]` : '[image]'}</span>;
        },
      }}
    >
      {children}
    </ReactMarkdown>
  );
}
