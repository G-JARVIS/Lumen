import { TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';

import { ApiError } from '../../lib/api/errors';
import { cn } from '../../lib/cn';
import { Button } from '../ui/button';
import { Illustration, type IllustrationKind } from './illustrations';

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof TypeError) return 'The server could not be reached. Check your connection.';
  return 'Something went wrong.';
}

export function ErrorState({
  title,
  error,
  onRetry,
  className,
}: {
  title: string;
  error?: unknown;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        'flex flex-col items-start gap-3 rounded-md border border-hairline bg-surface p-6',
        className,
      )}
    >
      <div className="flex items-center gap-2 text-expense">
        <TriangleAlert className="size-4" aria-hidden />
        <p className="text-body font-medium">{title}</p>
      </div>
      {error !== undefined ? (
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

export function EmptyState({
  title,
  body,
  action,
  illustration,
  className,
}: {
  title: string;
  body?: ReactNode;
  action?: ReactNode;
  illustration?: IllustrationKind;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-col items-center gap-2 px-6 py-10 text-center', className)}>
      {illustration ? <Illustration kind={illustration} className="mb-2" /> : null}
      <p className="font-display text-h3">{title}</p>
      {body ? <p className="max-w-sm text-body-sm text-ink-muted">{body}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}
