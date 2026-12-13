import { TriangleAlert } from 'lucide-react';
import { useId, type ReactNode } from 'react';

import { cn } from '../../lib/cn';
import { errorMessage } from '../layout/states';
import { Button } from './button';

/** Shimmer placeholder (transform-only shimmer; static under reduced motion). */
export function Skeleton({ className }: { className?: string }) {
  return <span aria-hidden className={cn('skeleton block rounded-xs', className)} />;
}

/** A row of skeleton lines; the container announces "Loading" once. */
export function SkeletonLines({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn('flex flex-col gap-3', className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton
          key={i}
          className={cn('h-4', i % 3 === 2 ? 'w-2/5' : i % 2 ? 'w-3/4' : 'w-full')}
        />
      ))}
    </div>
  );
}

interface PanelProps {
  title?: ReactNode;
  description?: ReactNode;
  /** Right-aligned header slot (filters, "See all", badges). */
  action?: ReactNode;
  /** Model-generated content: marks the panel with data-ai and the aurora hairline. */
  ai?: boolean;
  /** Heading level of the title: 3 when the panel sits under a section heading. */
  level?: 2 | 3;
  className?: string;
  bodyClassName?: string;
  children: ReactNode;
}

/** The card every widget sits in: flat surface + hairline, one idea per card. */
export function Panel({
  title,
  description,
  action,
  ai,
  level = 2,
  className,
  bodyClassName,
  children,
}: PanelProps) {
  const id = useId();
  const Heading = `h${level}` as const;
  return (
    <section
      aria-labelledby={title ? id : undefined}
      data-ai={ai ? '' : undefined}
      className={cn(
        'relative flex min-w-0 flex-col rounded-md border border-hairline bg-surface p-5 sm:p-6',
        className,
      )}
    >
      {ai ? (
        <span
          aria-hidden
          className="aurora-fill pointer-events-none absolute inset-x-6 top-0 h-px rounded-full"
        />
      ) : null}
      {title || action ? (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            {title ? (
              <Heading id={id} className="text-h3 font-semibold text-ink">
                {title}
              </Heading>
            ) : null}
            {description ? (
              <p className="mt-0.5 text-body-sm text-ink-muted">{description}</p>
            ) : null}
          </div>
          {action ? (
            <div className="flex max-w-full shrink-0 items-center gap-2">{action}</div>
          ) : null}
        </header>
      ) : null}
      <div className={cn('min-w-0 flex-1', bodyClassName)}>{children}</div>
    </section>
  );
}

/** The slice of a TanStack query a widget needs; pass `isPending` as isLoading. */
export interface Loadable<T> {
  data: T | undefined;
  isLoading?: boolean;
  error?: unknown;
  onRetry?: () => void;
}

/** Adapts a TanStack query result: pending → skeleton, error → retry, data kept on refetch errors. */
export function fromQuery<T>(q: {
  data: T | undefined;
  isPending: boolean;
  error: unknown;
  refetch: () => unknown;
}): Loadable<T> {
  return {
    data: q.data,
    isLoading: q.isPending,
    error: q.error ?? undefined,
    onRetry: () => void q.refetch(),
  };
}

/** Compact error for inside a panel (the panel already provides the card). */
export function InlineError({
  title,
  error,
  onRetry,
}: {
  title: string;
  error?: unknown;
  onRetry?: () => void;
}) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 py-4">
      <p className="flex items-center gap-2 text-body-sm font-medium text-expense">
        <TriangleAlert className="size-4" aria-hidden />
        {title}
      </p>
      {error !== undefined && error !== null ? (
        <p className="text-body-sm text-ink-muted">{errorMessage(error)}</p>
      ) : null}
      {onRetry ? (
        <Button size="sm" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

interface LoadStateProps<T> {
  state: Loadable<T>;
  /** Shown while loading with no data yet. Marked busy for assistive tech. */
  skeleton: ReactNode;
  /** Rendered when the data is present but has nothing to show. */
  isEmpty?: (data: T) => boolean;
  empty: ReactNode;
  errorTitle?: string;
  children: (data: T) => ReactNode;
}

/**
 * Loading → skeleton, error without data → inline error with retry, empty → empty state, else the
 * widget. Data already on screen stays on screen during a refetch or a failed refetch.
 */
export function LoadState<T>({
  state,
  skeleton,
  isEmpty,
  empty,
  errorTitle = 'This could not be loaded',
  children,
}: LoadStateProps<T>) {
  const { data, isLoading, error, onRetry } = state;
  if (data === undefined) {
    if (error) return <InlineError title={errorTitle} error={error} onRetry={onRetry} />;
    if (isLoading !== false)
      return (
        <div aria-busy="true">
          <span className="sr-only">Loading</span>
          {skeleton}
        </div>
      );
    return <>{empty}</>;
  }
  if (isEmpty?.(data)) return <>{empty}</>;
  return <>{children(data)}</>;
}
