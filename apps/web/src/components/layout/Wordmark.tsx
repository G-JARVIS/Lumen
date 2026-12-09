import { cn } from '../../lib/cn';

/** Display-serif wordmark with a marigold dot (decorative accent, not data). */
export function Wordmark({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span
      className={cn(
        'inline-flex items-baseline gap-0.5 font-display text-h2 font-medium tracking-tight',
        className,
      )}
    >
      {compact ? 'L' : 'Lumen'}
      <span
        aria-hidden
        className="inline-block size-1.5 translate-y-[-1px] rounded-full bg-accent"
      />
    </span>
  );
}
