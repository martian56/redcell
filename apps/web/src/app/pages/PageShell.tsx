import type { ReactNode } from 'react';

export function PageShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  void title;
  void subtitle;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        {actions ? (
          <div className="flex max-w-[860px] flex-wrap items-center gap-2 px-5 pt-5 [&>:first-child]:mr-auto">{actions}</div>
        ) : null}
        {children}
      </div>
    </div>
  );
}
