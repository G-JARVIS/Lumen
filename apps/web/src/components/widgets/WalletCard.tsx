import { Archive, CreditCard, Landmark, PiggyBank, Smartphone, Wallet } from 'lucide-react';
import type { ReactNode } from 'react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import { AnimatedMoney } from '../../motion';
import { Chip } from '../ui/chip';
import { Skeleton } from '../ui/panel';

type WalletResponse = components['schemas']['WalletResponse'];
type WalletType = components['schemas']['WalletType'];

export const WALLET_TYPE: Record<WalletType, { label: string; icon: typeof Wallet }> = {
  bank: { label: 'Bank account', icon: Landmark },
  savings: { label: 'Savings', icon: PiggyBank },
  cash: { label: 'Cash', icon: Wallet },
  upi: { label: 'UPI', icon: Smartphone },
  credit_card: { label: 'Credit card', icon: CreditCard },
};

interface WalletCardProps {
  wallet: WalletResponse;
  /** Makes the whole card a button (hover lift + press). */
  onOpen?: () => void;
  footer?: ReactNode;
  className?: string;
}

/**
 * A wallet's live, ledger-derived balance. Credit cards show what is owed and how much of the limit
 * is used (bar + words); a card's balance is negative when money is owed, as the API reports it.
 */
export function WalletCard({ wallet: w, onOpen, footer, className }: WalletCardProps) {
  const meta = WALLET_TYPE[w.type];
  const Icon = meta.icon;
  const isCard = w.type === 'credit_card';
  const owed = isCard ? Math.max(-w.balance_minor, 0) : 0;
  const Tag = onOpen ? 'button' : 'div';

  return (
    <Tag
      type={onOpen ? 'button' : undefined}
      onClick={onOpen}
      className={cn(
        'flex min-w-0 flex-col gap-4 rounded-md border border-hairline bg-surface p-5 text-left',
        onOpen && 'lift cursor-pointer hover:border-border-strong',
        w.is_archived && 'opacity-70',
        className,
      )}
    >
      <div className="flex w-full items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-sm bg-surface-2 text-ink">
            <Icon className="size-[18px]" aria-hidden />
          </span>
          <div className="min-w-0">
            <p className="truncate text-body font-medium text-ink">{w.name}</p>
            <p className="text-caption text-ink-muted">{meta.label}</p>
          </div>
        </div>
        {w.is_archived ? (
          <Chip>
            <Archive aria-hidden />
            Archived
          </Chip>
        ) : null}
      </div>

      {isCard ? (
        <CreditDetail wallet={w} owed={owed} />
      ) : (
        <div>
          <p className="text-caption text-ink-muted">Balance</p>
          <p className="mt-0.5 text-[1.625rem] leading-8 font-medium tracking-[-0.01em] text-ink">
            <AnimatedMoney minor={w.balance_minor} />
          </p>
        </div>
      )}
      {footer}
    </Tag>
  );
}

function CreditDetail({ wallet: w, owed }: { wallet: WalletResponse; owed: number }) {
  const limit = w.credit_limit_minor;
  const used = w.credit_utilization_percent;
  return (
    <div className="flex w-full flex-col gap-2">
      <div>
        <p className="text-caption text-ink-muted">
          {w.balance_minor > 0 ? 'In credit' : 'Outstanding'}
        </p>
        <p className="mt-0.5 text-[1.625rem] leading-8 font-medium tracking-[-0.01em] text-ink">
          <AnimatedMoney minor={w.balance_minor > 0 ? w.balance_minor : owed} />
        </p>
      </div>
      {limit !== null && used !== null && used !== undefined ? (
        <>
          <div
            role="meter"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(Math.min(used, 100))}
            aria-label="Credit limit used"
            className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2"
          >
            <div
              className="h-full rounded-full bg-info-mark"
              style={{ width: `${Math.min(Math.max(used, 0), 100)}%` }}
            />
          </div>
          <p className="num flex justify-between gap-2 text-caption text-ink-muted">
            <span>
              {Math.round(used)}% of {formatMoney(limit, { paise: 'never' })} used
            </span>
            {w.available_credit_minor !== null && w.available_credit_minor !== undefined ? (
              <span>{formatMoney(w.available_credit_minor, { paise: 'never' })} available</span>
            ) : null}
          </p>
        </>
      ) : (
        <p className="text-caption text-ink-muted">No credit limit set</p>
      )}
    </div>
  );
}

export function WalletCardSkeleton() {
  return (
    <div
      aria-hidden
      className="flex flex-col gap-4 rounded-md border border-hairline bg-surface p-5"
    >
      <div className="flex items-center gap-3">
        <Skeleton className="size-9 rounded-sm" />
        <div className="flex flex-col gap-1.5">
          <Skeleton className="h-4 w-28" />
          <Skeleton className="h-3 w-16" />
        </div>
      </div>
      <Skeleton className="h-7 w-36" />
    </div>
  );
}
