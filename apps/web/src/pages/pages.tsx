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
