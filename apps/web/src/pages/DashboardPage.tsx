import { format, subDays } from 'date-fns';
import { useMemo } from 'react';
import { Link, useNavigate } from 'react-router';

import { ReviewPanel } from '../components/ai/ReviewPanel';
import { useInsightActions } from '../components/ai/useInsightActions';
import { useRowFeedback } from '../components/ai/useRowFeedback';
import { LazyMount } from '../components/layout/LazyMount';
import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { InlineError, LoadState, Panel, fromQuery } from '../components/ui/panel';
import { BentoCell, BentoGrid } from '../components/widgets/Bento';
import { BudgetTides } from '../components/widgets/BudgetTides';
import { ForecastRibbon } from '../components/widgets/ForecastRibbon';
import { InsightStories } from '../components/widgets/Insights';
import {
  StatCard,
  StatCardSkeleton,
  moneyTrendLabel,
  percentChange,
  type StatDelta,
} from '../components/widgets/StatCard';
import { TransactionRow, TransactionRowSkeleton } from '../components/widgets/TransactionRow';
import { WalletCard, WalletCardSkeleton } from '../components/widgets/WalletCard';
import { useSession } from '../lib/api/session';
import { monthToDate, sameDaysLastMonth, toDayRange, toInstantRange } from '../lib/dates';
import {
  useAnalyticsSummary,
  useBudgetRisk,
  useBudgets,
  useCategories,
  useDailyTotals,
  useForecast,
  useInsights,
  useMonthlyTrend,
  useTransactions,
  useWallets,
  type AnalyticsSummary,
} from '../lib/queries';

export function greeting(hour: number): string {
  if (hour < 5) return 'Good evening';
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

/** A change vs the previous period, or null when there is nothing to compare against. */
export function deltaFrom(
  current: number,
  previous: number | undefined,
  context: string,
  goodWhen: StatDelta['goodWhen'],
): StatDelta | null {
  if (previous === undefined) return null;
  const percent = percentChange(current, previous);
  return percent === null ? null : { percent, context, goodWhen };
}

function Kpis({ today }: { today: Date }) {
  const mtd = monthToDate(today);
  const prev = sameDaysLastMonth(today);
  const summary = useAnalyticsSummary(toInstantRange(mtd));
  const previous = useAnalyticsSummary(toInstantRange(prev));
  const trend = useMonthlyTrend({ months: 6 });
  const wallets = useWallets();

  if (summary.data === undefined) {
    if (summary.error)
      return (
        <BentoCell>
          <Panel title="This month">
            <InlineError
              title="This month's figures could not be loaded"
              error={summary.error}
              onRetry={() => void summary.refetch()}
            />
          </Panel>
        </BentoCell>
      );
    return (
      <>
        {[0, 1, 2, 3].map((i) => (
          <BentoCell key={i} md={4} lg={3}>
            <StatCardSkeleton />
          </BentoCell>
        ))}
      </>
    );
  }

  const s: AnalyticsSummary = summary.data;
  const p: AnalyticsSummary | undefined = previous.data;
  const context = `vs 1–${format(prev.to, 'd MMM')}`;
  const months = trend.data ?? [];
  const expenses = months.map((m) => m.expense_minor);
  const incomes = months.map((m) => m.income_minor);
  const activeWallets = (wallets.data ?? []).filter((w) => !w.is_archived).length;

  return (
    <>
      <BentoCell md={4} lg={3}>
        <StatCard
          label="Net worth"
          minor={s.net_worth_minor}
          footnote={
            wallets.data
              ? `Across ${activeWallets} wallet${activeWallets === 1 ? '' : 's'}`
              : undefined
          }
        />
      </BentoCell>
      <BentoCell md={4} lg={3}>
        <StatCard
          label="Spent this month"
          minor={s.total_expense_minor}
          delta={deltaFrom(s.total_expense_minor, p?.total_expense_minor, context, 'down')}
          trend={expenses}
          trendTone="expense"
          trendLabel={moneyTrendLabel(`Spending, last ${expenses.length} months`, expenses)}
        />
      </BentoCell>
      <BentoCell md={4} lg={3}>
        <StatCard
          label="Income this month"
          minor={s.total_income_minor}
          delta={deltaFrom(s.total_income_minor, p?.total_income_minor, context, 'up')}
          trend={incomes}
          trendLabel={moneyTrendLabel(`Income, last ${incomes.length} months`, incomes)}
        />
      </BentoCell>
      <BentoCell md={4} lg={3}>
        <StatCard
          label="Savings rate"
          percent={s.total_income_minor > 0 ? s.savings_rate_percent : undefined}
          footnote={
            s.total_income_minor > 0
              ? `${format(today, 'MMMM')} to date`
              : 'No income recorded this month yet'
          }
        />
      </BentoCell>
    </>
  );
}

function WalletsPanel() {
  const navigate = useNavigate();
  const wallets = useWallets();
  return (
    <Panel
      title="Wallets"
      action={
        <Button size="sm" variant="quiet" asChild>
          <Link to="/wallets">See all</Link>
        </Button>
      }
    >
      <LoadState
        state={fromQuery(wallets)}
        errorTitle="Wallets could not be loaded"
        skeleton={
          <div className="flex flex-col gap-3">
            <WalletCardSkeleton />
            <WalletCardSkeleton />
          </div>
        }
        isEmpty={(d) => d.every((w) => w.is_archived)}
        empty={
          <EmptyState
            illustration="ledger"
            title="No active wallets"
            body="Add a bank account, UPI or cash wallet to begin."
          />
        }
      >
        {(list) => (
          <div className="flex flex-col gap-3">
            {list
              .filter((w) => !w.is_archived)
              .sort((a, b) => b.balance_minor - a.balance_minor)
              .slice(0, 3)
              .map((w) => (
                <WalletCard
                  key={w.id}
                  wallet={w}
                  onOpen={() => navigate(`/transactions?wallet=${w.id}`)}
                  className="p-4"
                />
              ))}
          </div>
        )}
      </LoadState>
    </Panel>
  );
}

function RecentTransactions() {
  const txns = useTransactions({ limit: 8 });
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
  const first = txns.data?.pages[0]?.items;
  const { rowProps, drawer } = useRowFeedback(categories.data);

  return (
    <>
      <Panel
        title="Recent activity"
        action={
          <Button size="sm" variant="quiet" asChild>
            <Link to="/transactions">All transactions</Link>
          </Button>
        }
        bodyClassName="-mx-3 sm:-mx-4"
      >
        <LoadState
          state={{ ...fromQuery(txns), data: first }}
          errorTitle="Transactions could not be loaded"
          skeleton={[0, 1, 2, 3].map((i) => (
            <TransactionRowSkeleton key={i} />
          ))}
          isEmpty={(d) => d.length === 0}
          empty={
            <EmptyState
              illustration="ledger"
              title="No transactions yet"
              body="Add one from the top bar, import a CSV, or simulate a few weeks from Settings."
            />
          }
        >
          {(items) => (
            <ul className="divide-y divide-hairline">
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
          )}
        </LoadState>
      </Panel>
      {drawer}
    </>
  );
}

function Forecast({ today }: { today: Date }) {
  const forecast = useForecast(30);
  // Actuals are context for the ribbon, so it renders without them while they load or if they fail.
  const daily = useDailyTotals(toDayRange({ from: subDays(today, 29), to: today }));
  return <ForecastRibbon {...fromQuery(forecast)} actuals={daily.data} />;
}

function Budgets() {
  const month = format(new Date(), 'yyyy-MM');
  const budgets = useBudgets(month);
  const risk = useBudgetRisk(month);
  return (
    <BudgetTides {...fromQuery(budgets)} risks={risk.data?.items} riskStatus={risk.data?.status} />
  );
}

function InsightsStrip() {
  const insights = useInsights({ status: 'open', limit: 12 });
  const { onFeedback, pending } = useInsightActions();
  return (
    <InsightStories
      {...fromQuery(insights)}
      onFeedback={onFeedback}
      pending={pending}
      title="Worth a look"
    />
  );
}

// Off-screen panels skip style, layout and paint until scrolled near (still in the a11y tree).
const BELOW_FOLD = '[content-visibility:auto] [contain-intrinsic-size:auto_520px]';

export default function DashboardPage() {
  const { user } = useSession();
  const today = useMemo(() => new Date(), []);
  const first = user?.full_name?.trim().split(/\s+/)[0];
  return (
    <>
      <PageHeader
        eyebrow={today.toLocaleDateString('en-IN', {
          weekday: 'long',
          day: 'numeric',
          month: 'long',
        })}
        title={first ? `${greeting(today.getHours())}, ${first}` : greeting(today.getHours())}
        className="mb-6"
      />
      <BentoGrid>
        <Kpis today={today} />
        <BentoCell lg={8}>
          <Forecast today={today} />
        </BentoCell>
        <BentoCell lg={4}>
          <Budgets />
        </BentoCell>
        {/* Below the fold at 1440×900 and on phones: mounted on approach or when idle, so they
            are not part of the first render (Stage 4F, Lighthouse TBT). */}
        <BentoCell lg={7} className={BELOW_FOLD}>
          <LazyMount label="recent activity">
            <RecentTransactions />
          </LazyMount>
        </BentoCell>
        <BentoCell lg={5} className={BELOW_FOLD}>
          <LazyMount label="review suggestions">
            <ReviewPanel />
          </LazyMount>
        </BentoCell>
        <BentoCell lg={8} className={BELOW_FOLD}>
          <LazyMount label="insights">
            <InsightsStrip />
          </LazyMount>
        </BentoCell>
        <BentoCell lg={4} className={BELOW_FOLD}>
          <LazyMount label="wallets">
            <WalletsPanel />
          </LazyMount>
        </BentoCell>
      </BentoGrid>
    </>
  );
}
