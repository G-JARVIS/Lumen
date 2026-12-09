import { useSearchParams } from 'react-router';

import { useInsightActions } from '../components/ai/useInsightActions';
import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { LoadState, Skeleton, fromQuery } from '../components/ui/panel';
import { SegmentedControl } from '../components/ui/segmented';
import { InsightCard } from '../components/widgets/Insights';
import { useInsights } from '../lib/queries';
import { StaggerItem } from '../motion';

type View = 'open' | 'all';

/** Every insight the models raised, newest first; "Open" hides the ones already answered. */
export default function InsightsPage() {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'all' ? 'all' : 'open';
  const insights = useInsights(view === 'open' ? { status: 'open', limit: 100 } : { limit: 100 });
  const { onFeedback, pending } = useInsightActions();

  return (
    <>
      <PageHeader
        title="Insights"
        description="Unusual activity the models noticed, with their reasons. They are suggestions: tell Lumen when one is wrong."
        actions={
          <SegmentedControl<View>
            aria-label="Which insights"
            value={view}
            onValueChange={(v) => setParams(v === 'all' ? { view: 'all' } : {}, { replace: true })}
            options={[
              { value: 'open', label: 'Open' },
              { value: 'all', label: 'All' },
            ]}
          />
        }
      />
      <LoadState
        state={fromQuery(insights)}
        errorTitle="Insights could not be loaded"
        skeleton={
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-56" />
            ))}
          </div>
        }
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="inbox"
            title={view === 'open' ? 'Nothing waiting for you' : 'No insights yet'}
            body={
              view === 'open'
                ? 'Every insight has an answer. New ones appear when Lumen spots an odd charge or a changed bill.'
                : 'When Lumen spots an odd charge or a changed bill, it will show up here.'
            }
          />
        }
      >
        {(list) => (
          <ul
            aria-label={`${list.length} insight${list.length === 1 ? '' : 's'}`}
            className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3 [&>*]:min-w-0"
          >
            {list.map((i, idx) => (
              <StaggerItem as="li" key={i.id} index={idx}>
                <InsightCard
                  insight={i}
                  onFeedback={(f) => onFeedback(i.id, f)}
                  pending={pending?.id === i.id ? pending.feedback : null}
                />
              </StaggerItem>
            ))}
          </ul>
        )}
      </LoadState>
    </>
  );
}
