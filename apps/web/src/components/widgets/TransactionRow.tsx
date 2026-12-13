import { ArrowDownLeft, ArrowLeftRight, ArrowUpRight, Check, Pencil } from 'lucide-react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { fmtDay, merchantName } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import { AiBadge } from '../ai/AiBadge';
import { asBand } from '../ai/band';
import { ReviewChip } from '../ai/ReviewChip';
import { Button } from '../ui/button';
import { Skeleton } from '../ui/panel';

type Transaction = components['schemas']['TransactionResponse'];

/** What the category cell shows, derived from the ledger row and its latest prediction. */
export type CategoryState =
  | { kind: 'plain'; name: string | null }
  | { kind: 'ai'; name: string }
  | { kind: 'review'; name: string }
  | { kind: 'suggested'; suggestion: string; name: string | null };

/**
 * AI contract (DESIGN_DIRECTION §8): the AI badge appears only when the applied category is the
 * model's own auto-applied choice; a user correction turns the row back into a plain ledger fact.
 */
export function categoryState(txn: Transaction, categoryName: string | null): CategoryState {
  const p = txn.prediction;
  if (!p || txn.type === 'transfer') return { kind: 'plain', name: categoryName };
  const band = asBand(p.band);
  // The API stores a suggest_only result as category_id = null AND needs_review = true, so the band
  // must be checked first: a suggestion is never shown as an applied (even tentative) category.
  if (band === 'suggest_only' && !txn.category_id)
    return { kind: 'suggested', suggestion: p.predicted_label, name: categoryName };
  if (txn.needs_review) return { kind: 'review', name: categoryName ?? p.predicted_label };
  if (band === 'auto_apply' && categoryName === p.predicted_label)
    return { kind: 'ai', name: categoryName };
  return { kind: 'plain', name: categoryName };
}

interface TransactionRowProps {
  txn: Transaction;
  /** Resolved from category_id by the caller (categories are a separate query). */
  categoryName: string | null;
  walletName?: string;
  onOpen?: () => void;
  /** Opens the Why drawer for the row's prediction. */
  onWhy?: () => void;
  /** Accept the model's category (review) or apply its suggestion (suggest_only). */
  onAccept?: () => void;
  onChangeCategory?: () => void;
  className?: string;
}

export function TransactionRow({
  txn,
  categoryName,
  walletName,
  onOpen,
  onWhy,
  onAccept,
  onChangeCategory,
  className,
}: TransactionRowProps) {
  const state = categoryState(txn, categoryName);
  const isTransfer = txn.type === 'transfer';
  const inflow = txn.type === 'income' || (isTransfer && txn.direction === 'inflow');
  const Icon = isTransfer ? ArrowLeftRight : inflow ? ArrowDownLeft : ArrowUpRight;
  const title = isTransfer ? `Transfer ${inflow ? 'in' : 'out'}` : merchantName(txn);
  const amount = formatMoney(inflow ? txn.amount_minor : -txn.amount_minor, { sign: 'always' });
  const date = fmtDay(txn.occurred_at, 'd MMM');

  return (
    <div
      data-ai={state.kind === 'plain' ? undefined : ''}
      className={cn(
        'group relative grid grid-cols-[auto_1fr_auto] items-center sm:grid-cols-[auto_1fr_auto_auto] gap-x-3 gap-y-1 px-3 py-3 sm:px-4',
        onOpen && 'hover:bg-surface-2',
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'row-span-2 flex size-9 items-center justify-center rounded-full sm:row-span-1',
          inflow ? 'bg-income-soft text-income' : 'bg-surface-2 text-ink-muted',
        )}
      >
        <Icon className="size-4" />
      </span>

      <div className="min-w-0">
        {onOpen ? (
          <button
            type="button"
            onClick={onOpen}
            className="block max-w-full truncate text-left text-body-sm font-medium text-ink after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-[-2px] focus-visible:after:outline-focus-ring focus-visible:after:outline"
            title={txn.merchant_raw ?? undefined}
          >
            {title}
          </button>
        ) : (
          <p
            className="truncate text-body-sm font-medium text-ink"
            title={txn.merchant_raw ?? undefined}
          >
            {title}
          </p>
        )}
        <p className="truncate text-caption text-ink-muted">
          <time dateTime={txn.occurred_at}>{date}</time>
          {walletName ? ` · ${walletName}` : ''}
          {isTransfer && txn.description ? ` · ${txn.description}` : ''}
        </p>
      </div>

      <p
        className={cn(
          // The fourth column whatever the row holds: transfers have no category cell.
          'num text-right text-num-table font-medium sm:order-last sm:col-start-4',
          inflow ? 'text-income' : isTransfer ? 'text-ink-muted' : 'text-ink',
        )}
      >
        {amount}
      </p>

      {/* Category / AI state: second line on phones, its own column from sm. */}
      {!isTransfer ? (
        <div className="relative z-10 col-[2/4] flex flex-wrap items-center gap-1.5 sm:col-auto sm:min-w-56 sm:justify-end">
          <CategoryCell
            state={state}
            onWhy={onWhy}
            onAccept={onAccept}
            onChange={onChangeCategory}
          />
        </div>
      ) : null}
    </div>
  );
}

function CategoryCell({
  state,
  onWhy,
  onAccept,
  onChange,
}: {
  state: CategoryState;
  onWhy?: () => void;
  onAccept?: () => void;
  onChange?: () => void;
}) {
  const why = onWhy ? (
    <button
      type="button"
      onClick={onWhy}
      className="rounded-xs px-1 text-caption font-medium text-ai underline-offset-2 hover:underline"
    >
      Why?
    </button>
  ) : null;

  switch (state.kind) {
    case 'plain':
      return (
        <span className={cn('text-body-sm', state.name ? 'text-ink' : 'text-ink-muted')}>
          {state.name ?? 'Uncategorised'}
        </span>
      );
    case 'ai':
      return (
        <>
          <span className="text-body-sm text-ink">{state.name}</span>
          <AiBadge />
          {why}
        </>
      );
    case 'review':
      return (
        <>
          <span className="text-body-sm text-ink">{state.name}</span>
          <ReviewChip band="review" label={state.name} />
          {why}
          {onAccept ? (
            <Button
              size="icon-sm"
              variant="ghost"
              onClick={onAccept}
              aria-label={`Confirm ${state.name}`}
            >
              <Check />
            </Button>
          ) : null}
          {onChange ? (
            <Button size="icon-sm" variant="ghost" onClick={onChange} aria-label="Change category">
              <Pencil />
            </Button>
          ) : null}
        </>
      );
    case 'suggested':
      return (
        <>
          <ReviewChip band="suggest_only" label={state.suggestion} />
          {why}
          {onAccept ? (
            <Button size="sm" variant="ghost" onClick={onAccept} className="h-7 px-2">
              Apply
            </Button>
          ) : null}
        </>
      );
  }
}

export function TransactionRowSkeleton() {
  return (
    <div
      aria-hidden
      className="grid grid-cols-[auto_1fr_auto] items-center gap-3 px-3 py-3 sm:px-4"
    >
      <Skeleton className="size-9 rounded-full" />
      <div className="flex flex-col gap-1.5">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-3 w-24" />
      </div>
      <Skeleton className="h-4 w-20" />
    </div>
  );
}
