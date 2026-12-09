import { subDays } from 'date-fns';
import { Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';

import { useRowFeedback } from '../components/ai/useRowFeedback';
import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { DateRangePicker, formatDayRange } from '../components/ui/date-range-picker';
import { ActiveFilters } from '../components/ui/filter-chips';
import { Input, Select } from '../components/ui/input';
import { LoadState, Panel, fromQuery } from '../components/ui/panel';
import { SegmentedControl } from '../components/ui/segmented';
import { TransactionRow, TransactionRowSkeleton } from '../components/widgets/TransactionRow';
import { dayParam, parseDayParam, toInstantRange, type DayRange } from '../lib/dates';
import {
  useCategories,
  useTransactions,
  useWallets,
  type TransactionFilters,
} from '../lib/queries';
import { useDebounced } from '../lib/useDebounced';

type TypeFilter = 'all' | 'expense' | 'income' | 'transfer';
const TYPES: { value: TypeFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'expense', label: 'Expenses' },
  { value: 'income', label: 'Income' },
  { value: 'transfer', label: 'Transfers' },
];
const DEFAULT_DAYS = 90;

/** URL ⇄ filters, so the analytics charts and wallet cards can deep-link into a filtered list. */
export function readFilters(params: URLSearchParams, today: Date) {
  const from = parseDayParam(params.get('from'));
  const to = parseDayParam(params.get('to'));
  const range: DayRange =
    from && to && from <= to ? { from, to } : { from: subDays(today, DEFAULT_DAYS - 1), to: today };
  const type = (TYPES.find((t) => t.value === params.get('type'))?.value ?? 'all') as TypeFilter;
  return {
    range,
    type,
    category: params.get('category') ?? '',
    wallet: params.get('wallet') ?? '',
    q: params.get('q') ?? '',
  };
}

export function toQuery(f: ReturnType<typeof readFilters>, search: string): TransactionFilters {
  return {
    ...toInstantRange(f.range),
    ...(f.type !== 'all' ? { type: f.type } : {}),
    ...(f.category ? { category_id: f.category } : {}),
    ...(f.wallet ? { wallet_id: f.wallet } : {}),
    ...(search.trim().length >= 2 ? { search: search.trim() } : {}),
  };
}

export default function TransactionsPage() {
  const today = useMemo(() => new Date(), []);
  const [params, setParams] = useSearchParams();
  const f = readFilters(params, today);
  const [searchText, setSearchText] = useState(f.q);
  const search = useDebounced(searchText);

  const set = (patch: Record<string, string | null>) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(patch)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );

  const txns = useTransactions(toQuery(f, search));
  const categories = useCategories();
  const wallets = useWallets();
  const names = useMemo(
    () => new Map((categories.data ?? []).map((c) => [c.id, c.name])),
    [categories.data],
  );
  const walletNames = useMemo(
    () => new Map((wallets.data ?? []).map((w) => [w.id, w.name])),
    [wallets.data],
  );
  const rows = useMemo(() => txns.data?.pages.flatMap((p) => p.items), [txns.data]);
  const { rowProps, drawer } = useRowFeedback(categories.data);

  const active = [
    f.category && {
      id: 'category',
      label: `Category: ${names.get(f.category) ?? '…'}`,
      onRemove: () => set({ category: null }),
    },
    f.wallet && {
      id: 'wallet',
      label: `Wallet: ${walletNames.get(f.wallet) ?? '…'}`,
      onRemove: () => set({ wallet: null }),
    },
    search.trim().length >= 2 && {
      id: 'q',
      label: `“${search.trim()}”`,
      onRemove: () => {
        setSearchText('');
        set({ q: null });
      },
    },
  ].filter((x): x is { id: string; label: string; onRemove: () => void } => Boolean(x));

  return (
    <>
      <PageHeader
        title="Transactions"
        description="Every entry, with the model's category and how sure it is."
      />
      <div className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <DateRangePicker
            value={f.range}
            onValueChange={(r) => set({ from: dayParam(r.from), to: dayParam(r.to) })}
            today={today}
            maxDays={366}
          />
          <SegmentedControl<TypeFilter>
            aria-label="Transaction type"
            value={f.type}
            onValueChange={(t) => set({ type: t === 'all' ? null : t })}
            options={TYPES}
          />
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_200px_200px]">
          <label className="relative block">
            <span className="sr-only">Search merchant or description</span>
            <Search
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-muted"
              aria-hidden
            />
            <Input
              type="search"
              value={searchText}
              onChange={(e) => {
                setSearchText(e.target.value);
                set({ q: e.target.value.trim() || null });
              }}
              placeholder="Search merchant or description"
              className="pl-9"
            />
          </label>
          <Select
            aria-label="Category"
            value={f.category}
            onChange={(e) => set({ category: e.target.value || null })}
          >
            <option value="">All categories</option>
            {[...(categories.data ?? [])]
              .sort((a, b) => a.name.localeCompare(b.name))
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
          </Select>
          <Select
            aria-label="Wallet"
            value={f.wallet}
            onChange={(e) => set({ wallet: e.target.value || null })}
          >
            <option value="">All wallets</option>
            {(wallets.data ?? []).map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </Select>
        </div>
        {active.length ? (
          <ActiveFilters
            items={active}
            onClearAll={() => {
              setSearchText('');
              set({ category: null, wallet: null, q: null, type: null });
            }}
          />
        ) : null}
      </div>

      <Panel
        title={formatDayRange(f.range)}
        description={rows ? `${rows.length}${txns.hasNextPage ? '+' : ''} shown` : undefined}
        bodyClassName="-mx-3 sm:-mx-4"
      >
        <LoadState
          state={{ ...fromQuery(txns), data: rows }}
          errorTitle="Transactions could not be loaded"
          skeleton={[0, 1, 2, 3, 4, 5].map((i) => (
            <TransactionRowSkeleton key={i} />
          ))}
          isEmpty={(d) => d.length === 0}
          empty={
            <EmptyState
              illustration="ledger"
              title="Nothing matches"
              body="No transactions in this period with these filters."
            />
          }
        >
          {(items) => (
            <>
              <ul className="divide-y divide-hairline" aria-busy={txns.isFetching}>
                {items.map((t) => (
                  <li key={t.id}>
                    <TransactionRow
                      txn={t}
                      categoryName={t.category_id ? (names.get(t.category_id) ?? null) : null}
                      walletName={walletNames.get(t.wallet_id)}
                      {...rowProps(t)}
                    />
                  </li>
                ))}
              </ul>
              {txns.hasNextPage ? (
                <div className="flex justify-center px-4 pt-4">
                  <Button
                    variant="secondary"
                    loading={txns.isFetchingNextPage}
                    onClick={() => void txns.fetchNextPage()}
                  >
                    Load more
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
