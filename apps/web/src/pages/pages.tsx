/** Route modules for pages still on the interim body; each becomes its own file as widgets land. */
import { StagePage } from './StagePage';

export function BudgetsPage() {
  return (
    <StagePage
      title="Budgets"
      description="Where each budget stands, and where it is likely to end the month."
    />
  );
}
export function RecurringPage() {
  return (
    <StagePage
      title="Recurring"
      description="Subscriptions and bills the detector found, for you to confirm."
    />
  );
}
export function InsightsPage() {
  return (
    <StagePage
      title="Insights"
      description="Unusual activity the models noticed, with their reasons."
    />
  );
}
