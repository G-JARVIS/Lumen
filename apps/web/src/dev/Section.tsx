import type { ReactNode } from 'react';

export function Section({
  id,
  title,
  lede,
  children,
}: {
  id: string;
  title: string;
  lede?: string;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={`${id}-h`} className="border-t border-hairline pt-10 pb-14">
      <h2 id={`${id}-h`} className="font-display-optical text-h1">
        {title}
      </h2>
      {lede && <p className="mt-2 max-w-2xl text-body text-ink-muted">{lede}</p>}
      <div className="mt-8">{children}</div>
    </section>
  );
}

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-md border border-hairline bg-surface p-5 ${className}`}>
      {children}
    </div>
  );
}

export function Label({ children }: { children: ReactNode }) {
  return <p className="text-caption font-medium uppercase text-ink-muted">{children}</p>;
}
