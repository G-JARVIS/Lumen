import type { ReactNode } from 'react';

import { cn } from '../../lib/cn';

export function PageHeader({
  title,
  eyebrow,
  description,
  actions,
  className,
}: {
  title: ReactNode;
  eyebrow?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn('mb-8 flex flex-wrap items-end justify-between gap-4', className)}>
      <div className="min-w-0">
        {eyebrow ? <p className="mb-1 text-caption text-ink-muted">{eyebrow}</p> : null}
        <h1 className="font-display-optical text-h1">{title}</h1>
        {description ? (
          <p className="mt-2 max-w-2xl text-body text-ink-muted">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
