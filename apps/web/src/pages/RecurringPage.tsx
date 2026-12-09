import { useRecurringActions } from '../components/ai/useInsightActions';
import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { LoadState, Panel, fromQuery } from '../components/ui/panel';
import { SubscriptionCard, SubscriptionCardSkeleton } from '../components/widgets/SubscriptionCard';
import { formatMoney } from '../lib/money';
import { useRecurring, type RecurringCandidate } from '../lib/queries';

const SECTIONS = [
  {
    status: 'detected',
    title: 'To confirm',
    description: 'Payments that repeat on a schedule. Confirm the real ones.',
  },
  { status: 'confirmed', title: 'Confirmed', description: undefined },
  { status: 'rejected', title: 'Not recurring', description: undefined },
] as const;

function Grid({
  items,
  onDecide,
  pending,
}: {
  items: RecurringCandidate[];
  onDecide: ReturnType<typeof useRecurringActions>['onDecide'];
  pending: ReturnType<typeof useRecurringActions>['pending'];
}) {
  return (
    <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 [&>*]:min-w-0">
      {items.map((c) => (
        <li key={c.id}>
          <SubscriptionCard
            candidate={c}
            onDecide={(d) => onDecide(c, d)}
            pending={pending?.id === c.id ? pending.decision : null}
          />
        </li>
      ))}
    </ul>
  );
}

/** Recurring payments the detector found (`/recurring/detected`), grouped by your answer. */
export default function RecurringPage() {
  const recurring = useRecurring();
  const { onDecide, pending } = useRecurringActions();

  return (
    <>
      <PageHeader
        title="Recurring"
        description="Subscriptions and bills the detector found from repeated payments, for you to confirm."
      />
      <LoadState
        state={fromQuery(recurring)}
        errorTitle="Recurring payments could not be loaded"
        skeleton={
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <SubscriptionCardSkeleton key={i} />
            ))}
          </div>
        }
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="calendar"
            title="No recurring payments found yet"
            body="The detector needs a few payments to the same merchant on a regular schedule."
          />
        }
      >
        {(list) => {
          const confirmed = list.filter((c) => c.status === 'confirmed');
          // Integer paise: a sum of the API's own annualised figures, for confirmed ones only.
          const perYear = confirmed.reduce((sum, c) => sum + c.annualised_cost_minor, 0);
          return (
            <div className="flex flex-col gap-6">
              {confirmed.length ? (
                <p className="text-body text-ink-muted">
                  Your {confirmed.length} confirmed recurring payment
                  {confirmed.length === 1 ? ' adds' : 's add'} up to{' '}
                  <span className="num font-semibold text-ink">
                    {formatMoney(perYear, { paise: 'never' })}
                  </span>{' '}
                  a year.
                </p>
              ) : null}
              {SECTIONS.map((s) => {
                const items = list.filter((c) => c.status === s.status);
                if (!items.length) return null;
                return (
                  <Panel
                    key={s.status}
                    title={`${s.title} (${items.length})`}
                    description={s.description}
                  >
                    <Grid items={items} onDecide={onDecide} pending={pending} />
                  </Panel>
                );
              })}
            </div>
          );
        }}
      </LoadState>
    </>
  );
}
