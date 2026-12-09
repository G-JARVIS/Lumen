import { CalendarClock, Check, CircleCheck, X } from 'lucide-react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { fmtDay, titleCase } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import { AiBadge } from '../ai/AiBadge';
import { Button } from '../ui/button';
import { Chip } from '../ui/chip';
import { Hint } from '../ui/overlays';
import { Skeleton } from '../ui/panel';

type Candidate = components['schemas']['RecurringCandidateResponse'];

const PER: Record<string, string> = {
  weekly: 'week',
  monthly: 'month',
  quarterly: 'quarter',
  yearly: 'year',
};

interface SubscriptionCardProps {
  candidate: Candidate;
  onDecide?: (decision: 'confirm' | 'reject') => void;
  pending?: 'confirm' | 'reject' | null;
  className?: string;
}

/**
 * A recurring payment the detector found. Until the user confirms it, it is labelled as detected
 * (AI) and its next date is "around", because both are inferred from past payments.
 */
export function SubscriptionCard({
  candidate: c,
  onDecide,
  pending,
  className,
}: SubscriptionCardProps) {
  const per = PER[c.interval] ?? c.interval;
  const amount = formatMoney(c.amount_minor, { paise: 'never' });
  const detected = c.status === 'detected';

  return (
    <div
      data-ai={detected ? '' : undefined}
      className={cn(
        'flex flex-col gap-4 rounded-md border bg-surface p-5',
        detected ? 'border-dashed border-border-strong' : 'border-hairline',
        c.status === 'rejected' && 'opacity-70',
        className,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-body font-medium text-ink">{titleCase(c.merchant_norm)}</p>
          <p className="num text-body-sm text-ink">
            {c.is_variable ? 'About ' : ''}
            <span className="font-semibold">{amount}</span>
            <span className="text-ink-muted"> / {per}</span>
          </p>
        </div>
        {detected ? (
          <Hint content={c.reason}>
            <span tabIndex={0} className="rounded-full">
              <AiBadge label="Detected" />
            </span>
          </Hint>
        ) : c.status === 'confirmed' ? (
          <Chip tone="income">
            <CircleCheck aria-hidden />
            Confirmed
          </Chip>
        ) : (
          <Chip>
            <X aria-hidden />
            Not recurring
          </Chip>
        )}
      </div>

      <dl className="num grid grid-cols-2 gap-3 text-body-sm">
        <div>
          <dt className="text-caption text-ink-muted">Next payment</dt>
          <dd className="flex items-center gap-1.5 text-ink">
            <CalendarClock className="size-3.5 text-ink-muted" aria-hidden />
            {detected ? 'Around ' : ''}
            {fmtDay(c.expected_next_date, 'd MMM')}
          </dd>
        </div>
        <div>
          <dt className="text-caption text-ink-muted">Per year</dt>
          <dd className="text-ink">{formatMoney(c.annualised_cost_minor, { paise: 'never' })}</dd>
        </div>
      </dl>
      <p className="text-caption text-ink-muted">
        Seen {c.occurrence_count} times{c.is_variable ? ' · amount varies' : ''}
      </p>

      {detected && onDecide ? (
        <div className="flex gap-2 border-t border-hairline pt-3">
          <Button
            size="sm"
            variant="primary"
            loading={pending === 'confirm'}
            disabled={!!pending}
            onClick={() => onDecide('confirm')}
          >
            {pending === 'confirm' ? null : <Check aria-hidden />}
            It’s recurring
          </Button>
          <Button
            size="sm"
            variant="ghost"
            loading={pending === 'reject'}
            disabled={!!pending}
            onClick={() => onDecide('reject')}
          >
            Not recurring
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export function SubscriptionCardSkeleton() {
  return (
    <div
      aria-hidden
      className="flex flex-col gap-3 rounded-md border border-hairline bg-surface p-5"
    >
      <Skeleton className="h-5 w-28" />
      <Skeleton className="h-4 w-20" />
      <Skeleton className="h-10 w-full" />
    </div>
  );
}
