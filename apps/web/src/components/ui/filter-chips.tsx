import { Check, X } from 'lucide-react';
import type { ReactNode } from 'react';

import { cn } from '../../lib/cn';

const chip =
  'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-3 text-body-sm font-medium ' +
  'transition-transform duration-[var(--dur-instant)] active:scale-[var(--press)] [&_svg]:size-3.5';

interface FilterChipsProps<T extends string> {
  options: ReadonlyArray<{ value: T; label: ReactNode; count?: number }>;
  value: readonly T[];
  onValueChange: (value: T[]) => void;
  'aria-label': string;
  className?: string;
}

/**
 * Multi-select toggle chips (aria-pressed). The selected state is shown by a check icon and the
 * accent-soft fill, not by colour alone.
 */
export function FilterChips<T extends string>({
  options,
  value,
  onValueChange,
  className,
  ...aria
}: FilterChipsProps<T>) {
  const toggle = (v: T) =>
    onValueChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  return (
    <div role="group" className={cn('flex flex-wrap gap-2', className)} {...aria}>
      {options.map((o) => {
        const on = value.includes(o.value);
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => toggle(o.value)}
            className={cn(
              chip,
              on
                ? 'border-accent-mark bg-accent-soft text-accent-text'
                : 'border-border-strong bg-surface text-ink hover:bg-surface-2',
            )}
          >
            {on ? <Check aria-hidden /> : null}
            {o.label}
            {o.count !== undefined ? (
              <span className={cn('num text-caption', on ? 'text-accent-text' : 'text-ink-muted')}>
                {o.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

/** Applied filters as removable chips, plus "Clear all" when there is more than one. */
export function ActiveFilters({
  items,
  onClearAll,
  className,
}: {
  items: ReadonlyArray<{ id: string; label: string; onRemove: () => void }>;
  onClearAll?: () => void;
  className?: string;
}) {
  if (items.length === 0) return null;
  return (
    <div className={cn('flex flex-wrap items-center gap-2', className)}>
      <span className="text-caption text-ink-muted">Filtered by</span>
      {items.map((i) => (
        <button
          key={i.id}
          type="button"
          onClick={i.onRemove}
          aria-label={`Remove filter: ${i.label}`}
          className={cn(
            chip,
            'h-7 border-hairline bg-surface-2 pr-2 text-ink hover:border-border-strong',
          )}
        >
          {i.label}
          <X aria-hidden className="text-ink-muted" />
        </button>
      ))}
      {onClearAll && items.length > 1 ? (
        <button
          type="button"
          onClick={onClearAll}
          className="h-7 rounded-xs px-1 text-body-sm font-medium text-accent-text hover:underline"
        >
          Clear all
        </button>
      ) : null}
    </div>
  );
}
