import { Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';

import { AiBadge } from '../components/ai/AiBadge';
import { ConfidenceChip } from '../components/ai/ConfidenceChip';
import { ReviewChip } from '../components/ai/ReviewChip';
import { WhyDrawer } from '../components/ai/WhyDrawer';
import { EmptyState } from '../components/layout/states';
import type { IllustrationKind } from '../components/layout/illustrations';
import { Button } from '../components/ui/button';
import { Chip } from '../components/ui/chip';
import { ConfirmDialog } from '../components/ui/confirm-dialog';
import { DateRangePicker, rangePresets, type DayRange } from '../components/ui/date-range-picker';
import { ActiveFilters, FilterChips } from '../components/ui/filter-chips';
import { Hint, Kbd } from '../components/ui/overlays';
import { Panel, type Loadable } from '../components/ui/panel';
import { SegmentedControl } from '../components/ui/segmented';
import { SlideOver } from '../components/ui/sheet';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs';
import { BentoCell, BentoGrid } from '../components/widgets/Bento';
import { BudgetTides } from '../components/widgets/BudgetTides';
import { CategoryDonut } from '../components/widgets/CategoryDonut';
import { ForecastRibbon } from '../components/widgets/ForecastRibbon';
import { GoalRing, GoalRingSkeleton } from '../components/widgets/GoalRing';
import { HeatCalendar } from '../components/widgets/HeatCalendar';
import { InsightCard, InsightStories } from '../components/widgets/Insights';
import { MoneyRiver } from '../components/widgets/MoneyRiver';
import { ReviewStack } from '../components/widgets/ReviewStack';
import { SpendingTrend } from '../components/widgets/SpendingTrend';
import {
  StatCard,
  StatCardSkeleton,
  moneyTrendLabel,
  percentChange,
} from '../components/widgets/StatCard';
import { SubscriptionCard, SubscriptionCardSkeleton } from '../components/widgets/SubscriptionCard';
import { TransactionRow, TransactionRowSkeleton } from '../components/widgets/TransactionRow';
import { WalletCard, WalletCardSkeleton } from '../components/widgets/WalletCard';
import { setTheme } from '../design/theme';
import { ApiError } from '../lib/api/errors';
import * as fx from './fixtures';
import { useTheme } from './hooks';
import { Section } from './Section';

type DemoState = 'ready' | 'loading' | 'empty' | 'error';
const STATES: DemoState[] = ['ready', 'loading', 'empty', 'error'];

function initialState(): DemoState {
  const s = new URLSearchParams(window.location.search).get('state');
  return STATES.includes(s as DemoState) ? (s as DemoState) : 'ready';
}

/** Builds the Loadable a widget receives for the selected demo state. */
function loadable<T>(state: DemoState, data: T, empty: T): Loadable<T> {
  switch (state) {
    case 'ready':
      return { data, isLoading: false };
    case 'empty':
      return { data: empty, isLoading: false };
    case 'loading':
      return { data: undefined, isLoading: true };
    case 'error':
      return {
        data: undefined,
        isLoading: false,
        error: new ApiError(503, 'SERVICE_UNAVAILABLE', 'The service is temporarily unavailable.'),
        onRetry: () => toast('Retry requested'),
      };
  }
}

const sumLast = (n: number) => fx.monthlyTrend.slice(-n).map((m) => m.expense_minor);

export default function ComponentsPage() {
  const theme = useTheme();
  const [state, setStateRaw] = useState<DemoState>(initialState);
  const setState = (s: DemoState) => {
    setStateRaw(s);
    const url = new URL(window.location.href);
    url.searchParams.set('state', s);
    window.history.replaceState(null, '', url);
  };
  const L = <T,>(data: T, empty: T) => loadable(state, data, empty);

  return (
    <main className="mx-auto max-w-[1280px] px-4 py-10 sm:px-8">
      <header className="flex flex-wrap items-end justify-between gap-6 pb-8">
        <div>
          <p className="text-caption font-medium uppercase text-ink-muted">
            Lumen · /dev/components
          </p>
          <h1 className="mt-2 font-display-optical text-display">Components</h1>
          <p className="mt-3 max-w-xl text-body text-ink-muted">
            Every widget in its ready, loading, empty and error states. Data on this page is
            fixtures shaped exactly like API responses; app routes never import them.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <SegmentedControl
            aria-label="Widget state"
            value={state}
            onValueChange={setState}
            options={STATES.map((s) => ({ value: s, label: s[0].toUpperCase() + s.slice(1) }))}
          />
          <SegmentedControl
            aria-label="Theme"
            value={theme}
            onValueChange={(t) => setTheme(t)}
            options={[
              { value: 'light', label: 'Light' },
              { value: 'dark', label: 'Dark' },
            ]}
          />
        </div>
      </header>

      <Section
        id="dashboard"
        title="Dashboard composition"
        lede="The bento grid with the real widgets, in dashboard priority order."
      >
        <BentoGrid>
          {state === 'loading' ? (
            [0, 1, 2, 3].map((i) => (
              <BentoCell key={i} md={4} lg={3}>
                <StatCardSkeleton />
              </BentoCell>
            ))
          ) : (
            <>
              <BentoCell md={4} lg={3}>
                <StatCard
                  label="Net worth"
                  minor={fx.summary.net_worth_minor}
                  footnote="Across 5 wallets"
                />
              </BentoCell>
              <BentoCell md={4} lg={3}>
                <StatCard
                  label="Spent this month"
                  minor={fx.summary.total_expense_minor}
                  delta={{
                    percent: percentChange(29_870_00, 31_400_00) ?? 0,
                    context: 'vs same days of November',
                    goodWhen: 'down',
                  }}
                  trend={sumLast(6)}
                  trendTone="expense"
                  trendLabel={moneyTrendLabel('Spending, last 6 months', sumLast(6))}
                />
              </BentoCell>
              <BentoCell md={4} lg={3}>
                <StatCard
                  label="Income this month"
                  minor={fx.summary.total_income_minor}
                  delta={{ percent: 0, context: 'vs November', goodWhen: 'up' }}
                  trend={fx.monthlyTrend.map((m) => m.income_minor)}
                  trendLabel={moneyTrendLabel(
                    'Income, last 6 months',
                    fx.monthlyTrend.map((m) => m.income_minor),
                  )}
                />
              </BentoCell>
              <BentoCell md={4} lg={3}>
                <StatCard
                  label="Savings rate"
                  percent={fx.summary.savings_rate_percent}
                  delta={{ percent: 12, context: 'vs November', goodWhen: 'up' }}
                />
              </BentoCell>
            </>
          )}
          <BentoCell lg={8}>
            <ForecastRibbon
              {...L(fx.forecast, { ...fx.forecast, daily: [] })}
              actuals={fx.dailyActuals.slice(-30)}
            />
          </BentoCell>
          <BentoCell lg={4}>
            <Panel
              title="Wallets"
              action={
                <Button size="sm" variant="quiet">
                  See all
                </Button>
              }
            >
              <div className="flex flex-col gap-3">
                {state === 'loading' ? (
                  <>
                    <WalletCardSkeleton />
                    <WalletCardSkeleton />
                  </>
                ) : state === 'empty' ? (
                  <EmptyState
                    illustration="ledger"
                    title="No wallets yet"
                    body="Add a bank account, UPI or cash wallet to begin."
                  />
                ) : (
                  fx.wallets
                    .slice(0, 3)
                    .map((w) => (
                      <WalletCard
                        key={w.id}
                        wallet={w}
                        onOpen={() => toast(w.name)}
                        className="p-4"
                      />
                    ))
                )}
              </div>
            </Panel>
          </BentoCell>
          <BentoCell lg={7}>
            <BudgetTides {...L(fx.budgets, [])} risks={fx.budgetRisks} />
          </BentoCell>
          <BentoCell lg={5}>
            <ReviewStack
              {...L(fx.reviewQueue, [])}
              total={12}
              categories={fx.categories}
              onDecide={(e) => {
                toast(
                  e.decision.kind === 'confirm'
                    ? `Confirmed ${e.item.predicted_label}`
                    : 'Category changed',
                );
              }}
              onUndo={() => {
                toast('Undone');
              }}
              onEdit={() => toast('Edit transaction')}
            />
          </BentoCell>
          <BentoCell>
            <InsightStories
              {...L(fx.insightsList, [])}
              onFeedback={(_id, f) => toast(`Feedback: ${f}`)}
            />
          </BentoCell>
        </BentoGrid>
      </Section>

      <Section
        id="charts"
        title="Analytics charts"
        lede="Money River, Heat Calendar, category breakdown and monthly trend. Each has a text or table equivalent."
      >
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 [&>*]:min-w-0">
          <div className="lg:col-span-12">
            <MoneyRiver
              {...L(fx.flows, { ...fx.flows, nodes: [], links: [] })}
              onSelectNode={(n) => toast(`Filter: ${n.label}`)}
            />
          </div>
          <div className="lg:col-span-5">
            <HeatCalendar {...L(fx.dailyActuals, [])} onSelectDay={(d) => toast(`Filter: ${d}`)} />
          </div>
          <div className="lg:col-span-7">
            <CategoryDonut
              {...L(fx.breakdown, [])}
              onSelectCategory={(s) => toast(`Filter: ${s.name}`)}
            />
          </div>
          <div className="lg:col-span-12">
            <SpendingTrend {...L(fx.monthlyTrend, [])} />
          </div>
        </div>
      </Section>

      <Section
        id="ledger"
        title="Wallets and transactions"
        lede="All five wallet types, and rows for every AI band plus income, transfer and a user-corrected row."
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {state === 'loading'
            ? fx.wallets.map((w) => <WalletCardSkeleton key={w.id} />)
            : fx.wallets.map((w) => <WalletCard key={w.id} wallet={w} />)}
        </div>
        <Panel title="Recent transactions" className="mt-6" bodyClassName="-mx-3 sm:-mx-4">
          {state === 'loading' ? (
            [0, 1, 2, 3].map((i) => <TransactionRowSkeleton key={i} />)
          ) : state === 'empty' ? (
            <EmptyState
              illustration="ledger"
              title="No transactions yet"
              body="Add one, import a CSV or simulate a few days."
            />
          ) : (
            <ul className="divide-y divide-hairline">
              {fx.transactions.map((t) => (
                <li key={t.id}>
                  <TransactionRow
                    txn={t}
                    categoryName={fx.categoryName(t.category_id)}
                    walletName={fx.wallets.find((w) => w.id === t.wallet_id)?.name}
                    onOpen={() => toast('Open transaction')}
                    onWhy={t.prediction ? () => toast('Why drawer') : undefined}
                    onAccept={() => toast('Accepted')}
                    onChangeCategory={() => toast('Change category')}
                  />
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </Section>

      <Section
        id="planning"
        title="Goals and subscriptions"
        lede="Goal ring with a what-if slider (a calculation, not a forecast) and detected recurring payments."
      >
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3 [&>*]:min-w-0">
          {state === 'loading'
            ? [0, 1, 2].map((i) => <GoalRingSkeleton key={i} />)
            : fx.goals.map((g) => (
                <GoalRing
                  key={g.id}
                  goal={g}
                  today={fx.TODAY}
                  onContribute={() => toast('Add money')}
                />
              ))}
        </div>
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {state === 'loading'
            ? [0, 1, 2, 3].map((i) => <SubscriptionCardSkeleton key={i} />)
            : fx.recurringList.map((c) => (
                <SubscriptionCard
                  key={c.id}
                  candidate={c}
                  onDecide={(d) => toast(`Recurring: ${d}`)}
                />
              ))}
        </div>
      </Section>

      <AiSection />
      <PrimitivesSection />
    </main>
  );
}

function AiSection() {
  const [why, setWhy] = useState(false);
  const p = fx.transactions[1].prediction!;
  return (
    <Section
      id="ai"
      title="AI markers"
      lede="Confidence follows the model's band; the score is on hover and focus. Aurora appears only on model output."
    >
      <div className="flex flex-wrap items-center gap-3">
        <AiBadge />
        <ConfidenceChip band="auto_apply" confidence={0.97} />
        <ConfidenceChip band="review" confidence={0.81} />
        <ConfidenceChip band="suggest_only" confidence={0.41} />
        <ReviewChip band="review" label="Shopping" />
        <ReviewChip band="suggest_only" label="Bills & Utilities" />
        <Button variant="secondary" onClick={() => setWhy(true)}>
          Open Why drawer
        </Button>
      </div>
      <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-3 [&>*]:min-w-0">
        {fx.insightsList.slice(0, 3).map((i) => (
          <InsightCard key={i.id} insight={i} onFeedback={() => undefined} />
        ))}
      </div>
      <WhyDrawer
        open={why}
        onOpenChange={setWhy}
        prediction={p}
        subject={{ merchant: 'Amazon', amount_minor: 2_499_00 }}
        categories={fx.categories}
        onConfirm={() => {
          toast('Confirmed');
          setWhy(false);
        }}
        onCorrect={() => {
          toast('Corrected');
          setWhy(false);
        }}
      />
    </Section>
  );
}

const ILLUSTRATIONS: IllustrationKind[] = [
  'ledger',
  'chart',
  'calendar',
  'flow',
  'target',
  'inbox',
];

function PrimitivesSection() {
  const presets = rangePresets(fx.TODAY);
  const [range, setRange] = useState<DayRange>(presets[0].range);
  const [types, setTypes] = useState<string[]>(['expense']);
  const [confirm, setConfirm] = useState(false);
  const [sheet, setSheet] = useState(false);
  return (
    <Section
      id="primitives"
      title="Primitives"
      lede="Token-styled Radix building blocks used by every page."
    >
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        <Panel title="Buttons and chips">
          <div className="flex flex-wrap gap-2">
            <Button variant="primary">
              <Plus /> Add transaction
            </Button>
            <Button>Secondary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="quiet">Quiet</Button>
            <Button variant="danger">
              <Trash2 /> Delete
            </Button>
            <Button loading>Saving</Button>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Chip>Neutral</Chip>
            <Chip tone="income">+ Income</Chip>
            <Chip tone="expense">− Expense</Chip>
            <Chip tone="caution">⚠ Near limit</Chip>
            <Chip tone="info">ⓘ Info</Chip>
            <Chip tone="outline">Outline</Chip>
          </div>
        </Panel>

        <Panel title="Tabs and segmented control">
          <Tabs defaultValue="all">
            <TabsList aria-label="Transaction type">
              <TabsTrigger value="all">All</TabsTrigger>
              <TabsTrigger value="review">Needs review</TabsTrigger>
              <TabsTrigger value="recurring">Recurring</TabsTrigger>
            </TabsList>
            <TabsContent value="all" className="text-body-sm text-ink-muted">
              Every transaction in the period.
            </TabsContent>
            <TabsContent value="review" className="text-body-sm text-ink-muted">
              Rows the categoriser was unsure about.
            </TabsContent>
            <TabsContent value="recurring" className="text-body-sm text-ink-muted">
              Payments that repeat.
            </TabsContent>
          </Tabs>
        </Panel>

        <Panel title="Filters">
          <div className="flex flex-col gap-4">
            <DateRangePicker
              value={range}
              onValueChange={setRange}
              today={fx.TODAY}
              maxDays={366}
              className="self-start"
            />
            <FilterChips
              aria-label="Transaction type"
              value={types}
              onValueChange={setTypes}
              options={[
                { value: 'expense', label: 'Expenses', count: 412 },
                { value: 'income', label: 'Income', count: 9 },
                { value: 'transfer', label: 'Transfers', count: 6 },
                { value: 'review', label: 'Needs review', count: 12 },
              ]}
            />
            <ActiveFilters
              items={types.map((t) => ({
                id: t,
                label: t[0].toUpperCase() + t.slice(1),
                onRemove: () => setTypes(types.filter((x) => x !== t)),
              }))}
              onClearAll={() => setTypes([])}
            />
          </div>
        </Panel>

        <Panel title="Overlays, tooltip and keys">
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="danger" onClick={() => setConfirm(true)}>
              Delete wallet…
            </Button>
            <Button onClick={() => setSheet(true)}>Open slide-over</Button>
            <Hint content="Supplementary detail on hover and focus">
              <Button variant="ghost">Hover me</Button>
            </Hint>
            <span className="flex items-center gap-1 text-body-sm text-ink-muted">
              <Kbd>Ctrl</Kbd> <Kbd>K</Kbd> opens the palette
            </span>
          </div>
        </Panel>

        <Panel title="Empty-state illustrations" className="lg:col-span-2">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            {ILLUSTRATIONS.map((k) => (
              <EmptyState
                key={k}
                illustration={k}
                title={k[0].toUpperCase() + k.slice(1)}
                className="py-4"
              />
            ))}
          </div>
        </Panel>
      </div>

      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        tone="danger"
        title="Delete HDFC Savings?"
        description="Its 312 transactions will be deleted too. This cannot be undone."
        confirmLabel="Delete wallet"
        onConfirm={() => new Promise((r) => setTimeout(r, 600))}
      />
      <SlideOver
        open={sheet}
        onOpenChange={setSheet}
        title="Slide-over"
        description="From the right on desktop, a bottom sheet on phones."
      >
        <p className="text-body-sm text-ink-muted">Focus is trapped; Esc and the scrim close it.</p>
      </SlideOver>
    </Section>
  );
}
