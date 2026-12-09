import type { ReactNode } from 'react';

import { Wordmark } from '../../components/layout/Wordmark';

const POINTS = [
  'Every rupee from a ledger, in integer paise — balances are derived, never typed in.',
  'Categories suggested by a model that says how sure it is, and asks when it is not.',
  'Forecasts as honest ranges, with a clear flag when there is too little history.',
];

/** Split layout: an editorial panel (≥ 1024px) beside the form. No figures here — nothing faked. */
export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <aside className="hidden flex-col justify-between border-r border-hairline bg-surface-2 p-12 lg:flex">
        <Wordmark className="text-h1" />
        <div className="max-w-md">
          <p className="font-display-optical text-display">
            Know where it went. See where it's heading.
          </p>
          <ul className="mt-10 flex flex-col gap-5">
            {POINTS.map((p, i) => (
              <li key={p} className="flex gap-4 text-body text-ink-muted">
                <span className="num font-display text-h3 text-accent-text">
                  {String(i + 1).padStart(2, '0')}
                </span>
                <span>{p}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-caption text-ink-muted">
          A portfolio project. No bank connections; your data stays in this app.
        </p>
      </aside>

      <main id="main" className="flex flex-col px-6 py-10 sm:px-12">
        <Wordmark className="lg:hidden" />
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-12">
          <h1 className="font-display-optical text-h1">{title}</h1>
          <p className="mt-2 text-body text-ink-muted">{subtitle}</p>
          <div className="mt-8 animate-rise">{children}</div>
        </div>
      </main>
    </div>
  );
}
