import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// The react-markdown renderer, split into its own chunk so the markdown and remark
// libraries load on demand rather than in the initial bundle. react-markdown escapes
// raw HTML by default, so model output is safe to render.
export default function MarkdownBody({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        a: ({ node: _node, ...props }) => <a target="_blank" rel="noopener noreferrer" {...props} />,
      }}
    >
      {children}
    </ReactMarkdown>
  );
}
