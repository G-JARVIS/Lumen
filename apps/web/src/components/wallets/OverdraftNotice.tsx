import { CircleAlert, TriangleAlert } from 'lucide-react';

import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import type { Wallet } from '../../lib/queries';
import type { Overdraft } from '../../lib/wallets';

/**
 * Shown in a form when an amount is larger than what the wallet has. A warning when the wallet may
 * go below zero (the form still submits), an error when it is set to no-overdraft.
 */
export function OverdraftNotice({
  wallet,
  overdraft,
}: {
  wallet: Pick<Wallet, 'name' | 'type' | 'available_minor'>;
  overdraft: Overdraft;
}) {
  const card = wallet.type === 'credit_card';
  const short = formatMoney(overdraft.shortfallMinor);
  const has = formatMoney(wallet.available_minor ?? 0);
  const Icon = overdraft.blocked ? CircleAlert : TriangleAlert;
  return (
    <div
      role={overdraft.blocked ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-2 rounded-sm px-3 py-2 text-body-sm',
        overdraft.blocked ? 'bg-expense-soft text-expense' : 'bg-caution-soft text-caution',
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>
        <p className="font-medium">
          {card ? `${short} over the credit limit` : `${short} more than this wallet has`}
        </p>
        <p>
          {wallet.name} has {has} available.{' '}
          {overdraft.blocked
            ? `It is set to never go ${card ? 'over its limit' : 'below zero'}, so this can’t be saved. Use a smaller amount, or change that setting on the wallet’s page.`
            : card
              ? 'You can still go ahead. The card will show as over its limit.'
              : 'You can still go ahead. The wallet will show as overdrawn.'}
        </p>
      </div>
    </div>
  );
}
