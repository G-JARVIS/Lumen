import { useNavigate } from 'react-router';

import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { LoadState, fromQuery } from '../components/ui/panel';
import { WalletCard, WalletCardSkeleton } from '../components/widgets/WalletCard';
import { formatMoney } from '../lib/money';
import { useWallets, type Wallet } from '../lib/queries';

const ORDER: Record<Wallet['type'], number> = {
  bank: 0,
  savings: 1,
  upi: 2,
  credit_card: 3,
  cash: 4,
};

/** Net worth as the API computes it: the sum of every wallet's ledger-derived balance. */
export const netWorth = (list: readonly Wallet[]) =>
  list.reduce((sum, w) => sum + w.balance_minor, 0);

export default function WalletsPage() {
  const navigate = useNavigate();
  const wallets = useWallets();
  const active = (wallets.data ?? []).filter((w) => !w.is_archived);

  return (
    <>
      <PageHeader
        title="Wallets"
        description={
          wallets.data
            ? `Net worth ${formatMoney(netWorth(active))} across ${active.length} wallet${active.length === 1 ? '' : 's'}. Balances come from the ledger.`
            : 'Balances derived from the ledger, and credit utilisation.'
        }
      />
      <LoadState
        state={fromQuery(wallets)}
        errorTitle="Wallets could not be loaded"
        skeleton={
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <WalletCardSkeleton key={i} />
            ))}
          </div>
        }
        isEmpty={(d) => d.every((w) => w.is_archived)}
        empty={
          <EmptyState
            illustration="ledger"
            title="No active wallets"
            body="Archived wallets keep their history but are hidden here."
          />
        }
      >
        {(list) => (
          <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 [&>*]:min-w-0">
            {list
              .filter((w) => !w.is_archived)
              .sort((a, b) => ORDER[a.type] - ORDER[b.type] || a.name.localeCompare(b.name))
              .map((w) => (
                <li key={w.id}>
                  <WalletCard wallet={w} onOpen={() => navigate(`/transactions?wallet=${w.id}`)} />
                </li>
              ))}
          </ul>
        )}
      </LoadState>
    </>
  );
}
