import { ArrowLeftRight, Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router';

import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { LoadState, fromQuery } from '../components/ui/panel';
import { useRestoreWallet } from '../components/wallets/ArchiveWallet';
import { NetWorthInfo } from '../components/wallets/NetWorthInfo';
import { TransferModal } from '../components/wallets/TransferModal';
import { WalletFormModal } from '../components/wallets/WalletFormModal';
import {
  WalletCard,
  WalletCardSkeleton,
  WalletKind,
  walletGridClass,
} from '../components/widgets/WalletCard';
import { formatMoney } from '../lib/money';
import { useWallets, useWalletsHistory, type Wallet } from '../lib/queries';
import { byTypeThenName, netWorthOf } from '../lib/wallets';

const rupees = (minor: number) => formatMoney(minor, { paise: 'never' });

function NetWorthLine({ wallets }: { wallets: Wallet[] }) {
  const { assets, liabilities, net } = netWorthOf(wallets);
  return (
    <>
      Net worth <span className="num font-medium text-ink">{rupees(net)}</span>{' '}
      <NetWorthInfo assets={assets} liabilities={liabilities} />{' '}
      <span className="num">
        {rupees(assets)} in assets, {rupees(liabilities)} owed
      </span>
    </>
  );
}

function ArchivedWallets({ wallets }: { wallets: Wallet[] }) {
  const { restore, isPending } = useRestoreWallet();
  if (wallets.length === 0) return null;
  return (
    <section aria-labelledby="archived-h" className="mt-10">
      <h2 id="archived-h" className="text-h3 font-semibold">
        Archived
      </h2>
      <p className="mt-0.5 text-body-sm text-ink-muted">Kept with their history, not counted.</p>
      <ul className="mt-3 divide-y divide-hairline rounded-md border border-hairline bg-surface">
        {wallets.map((w) => (
          <li key={w.id} className="flex items-center justify-between gap-4 px-4 py-3">
            <div className="min-w-0">
              <Link
                to={`/wallets/${w.id}`}
                className="block truncate text-body-sm font-medium text-ink hover:underline"
              >
                {w.name}
              </Link>
              <p className="text-caption text-ink-muted">
                <WalletKind wallet={w} />
              </p>
            </div>
            <Button
              size="sm"
              disabled={isPending}
              onClick={() => restore(w)}
              aria-label={`Restore ${w.name}`}
            >
              Restore
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function WalletsPage() {
  const wallets = useWallets();
  const history = useWalletsHistory(30);
  const [adding, setAdding] = useState(false);
  const [transferring, setTransferring] = useState(false);
  const all = wallets.data ?? [];
  const active = all.filter((w) => !w.is_archived).sort(byTypeThenName);
  const trends = new Map(
    (history.data ?? []).map((h) => [h.wallet_id, h.points.map((p) => p.balance_minor)]),
  );
  const addButton = (
    <Button variant="primary" onClick={() => setAdding(true)}>
      <Plus aria-hidden />
      Add wallet
    </Button>
  );

  return (
    <>
      <PageHeader
        title="Wallets"
        description={
          wallets.data ? (
            <NetWorthLine wallets={all} />
          ) : (
            'What each account holds, worked out from its transactions.'
          )
        }
        actions={
          <>
            <Button onClick={() => setTransferring(true)}>
              <ArrowLeftRight aria-hidden />
              Transfer
            </Button>
            {addButton}
          </>
        }
      />
      <LoadState
        state={fromQuery(wallets)}
        errorTitle="Wallets could not be loaded"
        skeleton={
          <div className={walletGridClass(4)}>
            {[0, 1, 2, 3].map((i) => (
              <WalletCardSkeleton key={i} />
            ))}
          </div>
        }
        isEmpty={() => active.length === 0}
        empty={
          <EmptyState
            illustration="ledger"
            title="No active wallets"
            body="Add a bank account, UPI or cash wallet, or restore an archived one."
            action={addButton}
          />
        }
      >
        {() => (
          <ul className={walletGridClass(active.length)}>
            {active.map((w) => (
              <li key={w.id}>
                <WalletCard wallet={w} to={`/wallets/${w.id}`} history={trends.get(w.id)} />
              </li>
            ))}
          </ul>
        )}
      </LoadState>
      <ArchivedWallets wallets={all.filter((w) => w.is_archived)} />
      <WalletFormModal open={adding} onOpenChange={setAdding} />
      <TransferModal open={transferring} onOpenChange={setTransferring} wallets={all} />
    </>
  );
}
