/**
 * Tiny line illustrations for empty states. Hairline/ink-muted strokes only (no data colours, no
 * aurora), 56×56, decorative (aria-hidden): the empty state's text carries the meaning.
 */
export type IllustrationKind = 'ledger' | 'chart' | 'calendar' | 'flow' | 'target' | 'inbox';

const common = {
  width: 56,
  height: 56,
  viewBox: '0 0 56 56',
  fill: 'none',
  strokeWidth: 1.5,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

export function Illustration({ kind, className }: { kind: IllustrationKind; className?: string }) {
  return (
    <svg {...common} className={className}>
      <rect x="4" y="4" width="48" height="48" rx="14" className="fill-surface-2" />
      <g className="stroke-ink-muted">{paths[kind]}</g>
    </svg>
  );
}

const paths: Record<IllustrationKind, React.ReactNode> = {
  ledger: (
    <>
      <path d="M17 18h22M17 25h22M17 32h14" />
      <circle cx="37" cy="36" r="4" className="stroke-border-strong" />
      <path d="M40 39l3 3" className="stroke-border-strong" />
    </>
  ),
  chart: (
    <>
      <path d="M15 40h26" className="stroke-border-strong" />
      <path d="M18 36v-6M25 36V22M32 36v-9M39 36V18" />
    </>
  ),
  calendar: (
    <>
      <rect x="15" y="17" width="26" height="23" rx="4" />
      <path d="M15 24h26M21 14v5M35 14v5" />
      <path d="M21 30h2M27 30h2M33 30h2M21 35h2M27 35h2" className="stroke-border-strong" />
    </>
  ),
  flow: (
    <>
      <path d="M15 20c10 0 12 8 26 8M15 36c10 0 12-8 26-8" />
      <path d="M15 17v6M15 33v6M41 24v8" className="stroke-border-strong" strokeWidth={3} />
    </>
  ),
  target: (
    <>
      <circle cx="28" cy="28" r="12" />
      <circle cx="28" cy="28" r="6" className="stroke-border-strong" />
      <circle cx="28" cy="28" r="1" />
    </>
  ),
  inbox: (
    <>
      <path d="M15 30l4-12h18l4 12v8a2 2 0 0 1-2 2H17a2 2 0 0 1-2-2z" />
      <path d="M15 30h8l2 4h6l2-4h8" className="stroke-border-strong" />
    </>
  ),
};
