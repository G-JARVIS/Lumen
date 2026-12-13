import { Archive, ArchiveRestore, ArrowLeft, ArrowLeftRight, Pencil } from 'lucide-react';
import { useMemo, useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';

import { useRowFeedback } from '../components/ai/useRowFeedback';
import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { Chip } from '../components/ui/chip';
import { LoadState, Panel, Skeleton, fromQuery } from '../components/ui/panel';
import { ArchiveDialog, useRestoreWallet } from '../components/wallets/ArchiveWallet';
import { BalanceHistory } from '../components/wallets/BalanceHistory';
import { TransferModal } from '../components/wallets/TransferModal';
import { WalletFormModal } from '../components/wallets/WalletFormModal';
import { TransactionRow, TransactionRowSkeleton } from '../components/widgets/TransactionRow';
import { CreditMeter, OverdrawnChip, WalletKind } from '../components/widgets/WalletCard';
import { cn } from '../lib/cn';
import { formatMoney } from '../lib/money';
import { useCategories, useTransactions, useWallets, type Wallet } from '../lib/queries';
import { balanceFigure } from '../lib/wallets';
import { AnimatedMoney } from '../motion';

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-body-sm text-ink-muted">{label}</dt>
      <dd className="num text-right text-body-sm font-medium text-ink">{children}</dd>
    </div>
  );
}

function Position({ wallet: w }: { wallet: Wallet }) {
  const card = w.type === 'credit_card';
  const figure = balanceFigure(w.type, w.balance_minor);
  const opening = balanceFigure(w.type, w.opening_balance_minor);
  return (
    <Panel>
      <div className="flex min-h-6 items-center justify-between gap-2">
        <p className="text-body-sm text-ink-muted">{figure.label}</p>
        {w.is_overdrawn ? <OverdrawnChip /> : null}
      </div>
      <p
        className={cn(
          'mt-1 font-display-optical text-[2rem] leading-10',
          w.is_overdrawn ? 'text-expense' : 'text-ink',
        )}
      >
        <AnimatedMoney minor={figure.minor} paise="auto" />
      </p>
      {card ? (
        <div className="mt-3">
          <CreditMeter wallet={w} paise="auto" />
        </div>
      ) : null}
      <dl className="mt-3 divide-y divide-hairline border-t border-hairline">
        {card && w.credit_limit_minor !== null ? (
          <Fact label="Credit limit">{formatMoney(w.credit_limit_minor)}</Fact>
        ) : null}
        <Fact label={card ? 'Paid this month' : 'In this month'}>
          {formatMoney(w.month_in_minor)}
        </Fact>
        <Fact label={card ? 'Charged this month' : 'Out this month'}>
          {formatMoney(w.month_out_minor)}
        </Fact>
        <Fact label={card ? `Started with, ${opening.label.toLowerCase()}` : 'Opening balance'}>
          {formatMoney(opening.minor)}
        </Fact>
        <Fact label={card ? 'Over the limit' : 'Below zero'}>
          {w.allow_overdraft ? 'Allowed, with a warning' : 'Not allowed'}
        </Fact>
      </dl>
    </Panel>
  );
}

function WalletTransactions({ wallet: w }: { wallet: Wallet }) {
  const txns = useTransactions({ wallet_id: w.id, limit: 20 });
  const categories = useCategories();
  const names = useMemo(
    () => new Map((categories.data ?? []).map((c) => [c.id, c.name])),
    [categories.data],
  );
  const rows = useMemo(() => txns.data?.pages.flatMap((p) => p.items), [txns.data]);
  const { rowProps, drawer } = useRowFeedback(categories.data);
  return (
    <>
      <Panel
        title="Transactions"
        action={
          <Button size="sm" variant="quiet" asChild>
            <Link to={`/transactions?wallet=${w.id}`}>Search and filter</Link>
          </Button>
        }
        bodyClassName="-mx-3 sm:-mx-4"
      >
        <LoadState
          state={{ ...fromQuery(txns), data: rows }}
          errorTitle="Transactions could not be loaded"
          skeleton={[0, 1, 2, 3].map((i) => (
            <TransactionRowSkeleton key={i} />
          ))}
          isEmpty={(d) => d.length === 0}
          empty={
            <EmptyState
              illustration="ledger"
              title="No transactions in this wallet"
              body="Add one from the top bar, or transfer money in."
            />
          }
        >
          {(items) => (
            <>
              <ul className="divide-y divide-hairline">
                {items.map((t) => (
                  <li key={t.id}>
                    <TransactionRow
                      txn={t}
                      categoryName={t.category_id ? (names.get(t.category_id) ?? null) : null}
                      {...rowProps(t)}
                    />
                  </li>
                ))}
              </ul>
              {txns.hasNextPage ? (
                <div className="flex justify-center pt-4">
                  <Button
                    loading={txns.isFetchingNextPage}
                    onClick={() => void txns.fetchNextPage()}
                  >
                    Show more
                  </Button>
                </div>
              ) : null}
            </>
          )}
        </LoadState>
      </Panel>
      {drawer}
    </>
  );
}

function Detail({ wallet: w, all }: { wallet: Wallet; all: Wallet[] }) {
  const [dialog, setDialog] = useState<'edit' | 'archive' | 'transfer' | null>(null);
  const { restore, isPending } = useRestoreWallet();
  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };
  return (
    <>
      <PageHeader
        eyebrow={<BackLink />}
        title={<span className="break-words">{w.name}</span>}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <span>
              <WalletKind wallet={w} />
            </span>
            {w.is_archived ? (
              <Chip>
                <Archive aria-hidden />
                Archived
              </Chip>
            ) : null}
          </span>
        }
        actions={
          w.is_archived ? (
            <Button variant="primary" loading={isPending} onClick={() => restore(w)}>
              <ArchiveRestore aria-hidden />
              Restore
            </Button>
          ) : (
            <>
              <Button onClick={() => setDialog('archive')}>
                <Archive aria-hidden />
                Archive
              </Button>
              <Button onClick={() => setDialog('edit')}>
                <Pencil aria-hidden />
                Edit
              </Button>
              <Button variant="primary" onClick={() => setDialog('transfer')}>
                <ArrowLeftRight aria-hidden />
                Transfer
              </Button>
            </>
          )
        }
      />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] [&>*]:min-w-0">
        <Position wallet={w} />
        <BalanceHistory wallet={w} />
        <div className="lg:col-span-2">
          <WalletTransactions wallet={w} />
        </div>
      </div>
      <WalletFormModal open={dialog === 'edit'} onOpenChange={close} wallet={w} />
      <ArchiveDialog wallet={w} open={dialog === 'archive'} onOpenChange={close} />
      <TransferModal
        open={dialog === 'transfer'}
        onOpenChange={close}
        wallets={all}
        fromId={w.id}
      />
    </>
  );
}

function BackLink() {
  return (
    <Link
      to="/wallets"
      className="inline-flex items-center gap-1 text-body-sm text-ink-muted hover:text-ink"
    >
      <ArrowLeft className="size-4" aria-hidden />
      Wallets
    </Link>
  );
}

export default function WalletDetailPage() {
  const { walletId } = useParams();
  const wallets = useWallets();
  const wallet = wallets.data?.find((w) => w.id === walletId);
  if (wallet && wallets.data) return <Detail wallet={wallet} all={wallets.data} />;
  return (
    <>
      <PageHeader eyebrow={<BackLink />} title="Wallet" />
      <LoadState
        state={fromQuery(wallets)}
        errorTitle="This wallet could not be loaded"
        skeleton={<Skeleton className="h-[320px] w-full rounded-md" />}
        isEmpty={() => true}
        empty={
          <EmptyState
            illustration="ledger"
            title="Wallet not found"
            body="It may belong to another account, or the link may be wrong."
            action={
              <Button asChild>
                <Link to="/wallets">See your wallets</Link>
              </Button>
            }
          />
        }
      >
        {() => null}
      </LoadState>
    </>
  );
}
