import { toast } from 'sonner';

import { titleCase } from '../../lib/format';
import {
  useInsightFeedback,
  useRecurringDecision,
  type InsightFeedback,
  type RecurringCandidate,
  type RecurringDecision,
} from '../../lib/queries';
import { errorMessage } from '../layout/states';

// Only what the API does: "not useful" and "dismiss" lower the weight of that anomaly type for
// this user; "correct" records the answer.
const INSIGHT_DONE: Record<InsightFeedback, string> = {
  correct: 'Marked correct. Thanks for confirming.',
  not_useful: 'Marked not useful. Lumen will flag this kind of pattern less often.',
  dismiss: 'Dismissed. Lumen will flag this kind of pattern less often.',
};

/**
 * Insight feedback with a toast for the result (also the screen-reader announcement). The toast id
 * is per insight, so a double press updates one toast instead of stacking two.
 */
export function useInsightActions() {
  const { submit, pending } = useInsightFeedback();
  const onFeedback = (id: string, feedback: InsightFeedback) => {
    submit({ id, feedback }).then(
      () => toast.success(INSIGHT_DONE[feedback], { id: `insight:${id}` }),
      (e: unknown) =>
        toast.error(`Your feedback was not saved. ${errorMessage(e)}`, { id: `insight:${id}` }),
    );
  };
  return { onFeedback, pending };
}

/** Confirm / Not recurring with a result toast, as above. */
export function useRecurringActions() {
  const { submit, pending } = useRecurringDecision();
  const onDecide = (c: RecurringCandidate, decision: RecurringDecision) => {
    const name = titleCase(c.merchant_norm);
    submit({ id: c.id, decision }).then(
      () =>
        toast.success(
          decision === 'confirm'
            ? `${name} confirmed as recurring`
            : `${name} marked not recurring`,
          { id: `recurring:${c.id}` },
        ),
      (e: unknown) =>
        toast.error(`${name} was not updated. ${errorMessage(e)}`, { id: `recurring:${c.id}` }),
    );
  };
  return { onDecide, pending };
}
