import {
  ArrowDownLeft,
  ArrowUpRight,
  CreditCard,
  Landmark,
  PiggyBank,
  Smartphone,
  TriangleAlert,
  Wallet,
} from 'lucide-react';
import { Link } from 'react-router';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import { balanceFigure, creditStatus, maskedNumber, type CreditLevel } from '../../lib/wallets';
import { AnimatedMoney } from '../../motion';
import { Chip } from '../ui/chip';
import { TruncatedHint } from '../ui/overlays';
import { Skeleton } from '../ui/panel';
import { Sparkline } from './StatCard';

type WalletResponse = components['schemas']['WalletResponse'];
type WalletType = components['schemas']['WalletType'];

export const WALLET_TYPE: Record<WalletType, { label: string; icon: typeof Wallet }> = {
  bank: { label: 'Bank account', icon: Landmark },
  savings: { label: 'Savings', icon: PiggyBank },
  cash: { label: 'Cash', icon: Wallet },
  upi: { label: 'UPI', icon: Smartphone },
  credit_card: { label: 'Credit card', icon: CreditCard },
};

const rupees = (minor: number) => formatMoney(minor, { paise: 'never' });

/** "Bank account ••4821", with the digits read out as words. */
export function WalletKind({ wallet: w }: { wallet: WalletResponse }) {
  const masked = maskedNumber(w.account_last4);
  return (
    <>
      {WALLET_TYPE[w.type].label}
      {masked ? (
        <span className="num">
          <span aria-hidden> {masked}</span>
          <span className="sr-only"> ending in {w.account_last4}</span>
        </span>
      ) : null}
    </>
  );
}

export function OverdrawnChip() {
  return (
    <Chip tone="expense">
      <TriangleAlert aria-hidden />
      Overdrawn
    </Chip>
  );
}

const LEVEL: Record<CreditLevel, { bar: string; text: string }> = {
  ok: { bar: 'bg-info-mark', text: 'text-ink-muted' },
  near: { bar: 'bg-caution-mark', text: 'text-caution' },
  over: { bar: 'bg-expense-mark', text: 'text-expense' },
};

/** Share of the credit limit used: bar, percentage, and words for the state. */
export function CreditMeter({
  wallet: w,
  paise = 'never',
}: {
  wallet: WalletResponse;
  paise?: 'auto' | 'never';
}) {
  const used = w.credit_utilization_percent;
  if (w.credit_limit_minor === null || used === null || used === undefined)
    return (
      <div className="flex h-10 items-end text-caption text-ink-muted">No credit limit set</div>
    );
  const { level, text } = creditStatus(w, paise);
  const percent = Math.round(used);
  return (
    <div className="h-10 text-caption">
      <div className="flex h-5 items-center gap-2">
        <div
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.min(percent, 100)}
          aria-valuetext={`${percent}% of ${rupees(w.credit_limit_minor)} used. ${text}`}
          aria-label="Credit limit used"
          data-level={level}
          className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-surface-2"
        >
          <div
            className={cn('h-full rounded-full', LEVEL[level].bar)}
            style={{ width: `${Math.min(Math.max(used, 0), 100)}%` }}
          />
        </div>
        <span className="num text-ink-muted">{percent}% used</span>
      </div>
      <p className={cn('num flex h-5 items-center gap-1', LEVEL[level].text)}>
        {level !== 'ok' ? <TriangleAlert className="size-3.5 shrink-0" aria-hidden /> : null}
        <span className="truncate">{text}</span>
      </p>
    </div>
  );
}

function MonthFlows({ wallet: w }: { wallet: WalletResponse }) {
  return (
    <div className="h-10 text-caption text-ink-muted">
      <p className="flex h-5 items-center">This month</p>
      <p className="num flex h-5 items-center justify-between gap-2">
        <span className="flex items-center gap-1">
          <ArrowDownLeft className="size-3.5" aria-hidden />
          In {rupees(w.month_in_minor)}
        </span>
        <span className="flex items-center gap-1">
          <ArrowUpRight className="size-3.5" aria-hidden />
          Out {rupees(w.month_out_minor)}
        </span>
      </p>
    </div>
  );
}

interface WalletCardProps {
  wallet: WalletResponse;
  /** Makes the whole card a link to this address. */
  to?: string;
  /** End-of-day balances, oldest first, for the sparkline. */
  history?: readonly number[];
  className?: string;
}

/**
 * A wallet's live, ledger-derived balance. Every card has the same rows at the same heights (name
 * and type, label, balance with sparkline, two-line footer), so figures line up across a grid row
 * whatever the type. Whole rupees here; paise are on the wallet's own page.
 */
export function WalletCard({ wallet: w, to, history, className }: WalletCardProps) {
  const Icon = WALLET_TYPE[w.type].icon;
  const isCard = w.type === 'credit_card';
  const figure = balanceFigure(w.type, w.balance_minor);
  const trend = isCard ? history?.map((v) => -v) : history;

  return (
    <div
      className={cn(
        'relative flex h-full min-w-0 flex-col rounded-md border border-hairline bg-surface p-5',
        to &&
          'lift hover:border-border-strong has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-2 has-[a:focus-visible]:outline-focus-ring',
        className,
      )}
    >
      <div className="flex items-center gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-sm bg-surface-2 text-ink">
          <Icon className="size-[18px]" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          {to ? (
            <TruncatedHint content={w.name}>
              <Link
                to={to}
                className="block truncate text-body font-medium text-ink outline-none after:absolute after:inset-0"
              >
                {w.name}
              </Link>
            </TruncatedHint>
          ) : (
            <TruncatedHint content={w.name}>
              <p className="truncate text-body font-medium text-ink">{w.name}</p>
            </TruncatedHint>
          )}
          <p className="truncate text-caption text-ink-muted">
            <WalletKind wallet={w} />
          </p>
        </div>
      </div>

      <div className="mt-4 flex h-6 items-center justify-between gap-2">
        <p className="text-caption text-ink-muted">{figure.label}</p>
        {w.is_overdrawn ? <OverdrawnChip /> : null}
      </div>
      <div className="flex h-8 items-center justify-between gap-3">
        <p
          className={cn(
            'text-[1.625rem] leading-8 font-medium tracking-[-0.01em]',
            w.is_overdrawn ? 'text-expense' : 'text-ink',
          )}
        >
          <AnimatedMoney minor={figure.minor} />
        </p>
        {trend ? <Sparkline values={trend} className="w-16 shrink" /> : null}
      </div>

      <div className="mt-auto pt-4">
        <div className="border-t border-hairline pt-3">
          {isCard ? <CreditMeter wallet={w} /> : <MonthFlows wallet={w} />}
        </div>
      </div>
    </div>
  );
}

export function WalletCardSkeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden
      className={cn('flex flex-col rounded-md border border-hairline bg-surface p-5', className)}
    >
      <div className="flex items-center gap-3">
        <Skeleton className="size-9 rounded-sm" />
        <div className="flex flex-col gap-1.5">
          <Skeleton className="h-4 w-28" />
          <Skeleton className="h-3 w-16" />
        </div>
      </div>
      <div className="mt-4 flex h-6 items-center">
        <Skeleton className="h-3 w-14" />
      </div>
      <Skeleton className="h-8 w-36" />
      <div className="mt-4 flex h-[53px] flex-col justify-end gap-2 border-t border-hairline">
        <Skeleton className="h-3 w-20" />
        <Skeleton className="h-3 w-full" />
      </div>
    </div>
  );
}

/**
 * The wallets grid. Equal-height cards in as many columns as fit. A fourth column needs cards of
 * at most 272px in the 1137px a 1440px window leaves, hence a 264px minimum; with five or nine
 * wallets four columns would leave the last card alone on its row, so those use three.
 */
export const walletGridClass = (count: number) =>
  cn(
    'grid auto-rows-fr gap-4 [&>*]:min-w-0',
    count > 1 && count % 4 === 1
      ? 'grid-cols-[repeat(auto-fill,minmax(min(100%,340px),1fr))]'
      : 'grid-cols-[repeat(auto-fill,minmax(min(100%,264px),1fr))]',
  );
