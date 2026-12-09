import { Check, ChevronLeft, ChevronRight, TriangleAlert } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import { cn } from '../../lib/cn';
import { fmtDay, titleCase } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import type { Insight, InsightFeedback } from '../../lib/queries/insights';
import { StaggerItem } from '../../motion';
import { AiBadge } from '../ai/AiBadge';
import { EmptyState } from '../layout/states';
import { Button } from '../ui/button';
import { Chip } from '../ui/chip';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

const TYPE_LABEL: Record<string, string> = {
  anomaly_amount_spike: 'Unusual amount',
  anomaly_burst_small: 'Burst of payments',
  anomaly_duplicate_charge: 'Possible duplicate',
  anomaly_recurring_price_change: 'Bill changed',
};

export const insightTypeLabel = (type: string) =>
  TYPE_LABEL[type] ?? titleCase(type.replace(/^anomaly_/, '').replace(/_/g, ' '));

const STATUS_TEXT: Record<string, string> = {
  correct: 'You marked this correct',
  not_useful: 'You marked this not useful',
  dismissed: 'Dismissed',
};

interface InsightCardProps {
  insight: Insight;
  onFeedback?: (feedback: InsightFeedback) => void;
  /** The feedback currently being sent, to show progress on that button. */
  pending?: InsightFeedback | null;
  className?: string;
}

/**
 * One model-generated observation, phrased as a suggestion ("may be"), with a way to disagree.
 * Low-confidence insights use the muted style and drop the aurora edge.
 */
export function InsightCard({ insight: i, onFeedback, pending, className }: InsightCardProps) {
  const p = i.payload;
  const muted = p?.low_confidence ?? false;
  const open = i.status === 'open';
  const merchant = p?.merchant_norm ? titleCase(p.merchant_norm) : null;
  const amount = p?.amount_minor !== undefined ? formatMoney(p.amount_minor) : null;
  const severe = i.severity === 'high' || i.severity === 'medium';

  return (
    <article
      data-ai=""
      aria-label={insightTypeLabel(i.type)}
      className={cn(
        'flex h-full flex-col gap-3 rounded-md p-5',
        muted ? 'border border-dashed border-hairline bg-surface' : 'aurora-edge',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <AiBadge />
        <span className={cn('text-body-sm font-semibold', muted ? 'text-ink-muted' : 'text-ink')}>
          {insightTypeLabel(i.type)}
        </span>
        <span className="ml-auto text-caption text-ink-muted">{fmtDay(i.created_at)}</span>
      </div>

      <div className="flex flex-1 flex-col gap-2">
        {amount || merchant ? (
          <p className={cn('text-body', muted ? 'text-ink-muted' : 'text-ink')}>
            {amount ? <span className="num font-medium">{amount}</span> : 'A payment'}
            {merchant ? <> at {merchant}</> : null} may be worth a look.
          </p>
        ) : null}
        {p && p.reasons.length ? (
          <ul className="flex flex-col gap-1 text-body-sm text-ink-muted">
            {p.reasons.map((r) => (
              <li key={r} className="flex gap-2">
                <span aria-hidden className="mt-2 size-1 shrink-0 rounded-full bg-ink-muted" />
                {r}
              </li>
            ))}
          </ul>
        ) : !p ? (
          <p className="text-body-sm text-ink-muted">
            The details for this insight could not be read.
          </p>
        ) : null}
        <div className="mt-1 flex flex-wrap gap-1.5">
          {muted ? <Chip tone="outline">Low confidence</Chip> : null}
          {severe && !muted ? (
            <Chip tone="caution">
              <TriangleAlert aria-hidden />
              {i.severity === 'high' ? 'Strong signal' : 'Moderate signal'}
            </Chip>
          ) : null}
        </div>
      </div>

      {open && onFeedback ? (
        <div
          className="-mx-1 flex flex-nowrap gap-1 border-t border-hairline pt-3"
          role="group"
          aria-label="Feedback"
        >
          <Button
            size="sm"
            variant="ghost"
            loading={pending === 'correct'}
            disabled={!!pending}
            onClick={() => onFeedback('correct')}
            className="px-2"
          >
            {pending === 'correct' ? null : <Check aria-hidden />}
            Correct
          </Button>
          <Button
            size="sm"
            variant="quiet"
            loading={pending === 'not_useful'}
            disabled={!!pending}
            onClick={() => onFeedback('not_useful')}
            className="px-2"
          >
            Not useful
          </Button>
          <Button
            size="sm"
            variant="quiet"
            loading={pending === 'dismiss'}
            disabled={!!pending}
            onClick={() => onFeedback('dismiss')}
            className="ml-auto px-2"
          >
            Dismiss
          </Button>
        </div>
      ) : !open ? (
        <p className="border-t border-hairline pt-3 text-caption text-ink-muted">
          {STATUS_TEXT[i.status] ?? titleCase(i.status.replace(/_/g, ' '))}
        </p>
      ) : null}
    </article>
  );
}

function InsightCardSkeleton() {
  return (
    <div className="flex w-[300px] shrink-0 flex-col gap-3 rounded-md border border-hairline p-5">
      <Skeleton className="h-5 w-32" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-3/4" />
      <Skeleton className="mt-4 h-8 w-full" />
    </div>
  );
}

interface InsightStoriesProps extends Loadable<Insight[]> {
  onFeedback?: (id: string, feedback: InsightFeedback) => void;
  pending?: { id: string; feedback: InsightFeedback } | null;
  title?: string;
}

/** A snap-scrolling strip of insight cards with visible scroll buttons and ←/→ when focused. */
export function InsightStories({
  onFeedback,
  pending,
  title = 'Insights',
  ...state
}: InsightStoriesProps) {
  const scroller = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ start: true, end: true });

  const measure = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    setEdges({
      start: el.scrollLeft <= 1,
      end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 1,
    });
  }, []);

  useEffect(() => {
    measure();
    const el = scroller.current;
    if (!el) return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [measure, state.data]);

  const page = (dir: 1 | -1) => {
    const el = scroller.current;
    if (!el) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollBy({
      left: dir * Math.max(el.clientWidth * 0.8, 300),
      behavior: reduced ? 'auto' : 'smooth',
    });
  };

  return (
    <Panel
      ai
      title={title}
      description="Patterns the models noticed. Tell Lumen when they are wrong."
      action={
        <div className="flex gap-1">
          <Button
            size="icon-sm"
            variant="secondary"
            aria-label="Previous insights"
            disabled={edges.start}
            onClick={() => page(-1)}
          >
            <ChevronLeft />
          </Button>
          <Button
            size="icon-sm"
            variant="secondary"
            aria-label="More insights"
            disabled={edges.end}
            onClick={() => page(1)}
          >
            <ChevronRight />
          </Button>
        </div>
      }
    >
      <LoadState
        state={state}
        errorTitle="Insights could not be loaded"
        skeleton={
          <div className="flex gap-4 overflow-hidden">
            <InsightCardSkeleton />
            <InsightCardSkeleton />
            <InsightCardSkeleton />
          </div>
        }
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="inbox"
            title="Nothing unusual right now"
            body="When Lumen spots an odd charge or a changed bill, it will show up here."
          />
        }
      >
        {(insights) => (
          <div
            ref={scroller}
            onScroll={measure}
            tabIndex={0}
            role="region"
            aria-label={`${insights.length} insights. Use the left and right arrow keys to scroll.`}
            onKeyDown={(e) => {
              if (e.key === 'ArrowRight') {
                e.preventDefault();
                page(1);
              } else if (e.key === 'ArrowLeft') {
                e.preventDefault();
                page(-1);
              }
            }}
            className="-mx-1 flex snap-x snap-mandatory gap-4 overflow-x-auto px-1 pt-1 pb-3 [scrollbar-width:thin]"
          >
            {insights.map((i, idx) => (
              <StaggerItem
                key={i.id}
                index={idx}
                className="w-[min(320px,84vw)] shrink-0 snap-start"
              >
                <InsightCard
                  insight={i}
                  onFeedback={onFeedback ? (f) => onFeedback(i.id, f) : undefined}
                  pending={pending?.id === i.id ? pending.feedback : null}
                />
              </StaggerItem>
            ))}
          </div>
        )}
      </LoadState>
    </Panel>
  );
}
