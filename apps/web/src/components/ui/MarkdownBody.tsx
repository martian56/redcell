import { Children, isValidElement, useState } from 'react';
import type { ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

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
            void navigator.clipboard?.writeText(text).then(() => {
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

export default function MarkdownBody({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        a: ({ node: _node, ...props }) => <a target="_blank" rel="noopener noreferrer" {...props} />,
        pre: ({ node: _node, children: kids }) => <CodeBlock>{kids}</CodeBlock>,
      }}
    >
      {children}
    </ReactMarkdown>
  );
}
