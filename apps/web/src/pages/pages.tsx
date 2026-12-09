/** Route modules for pages still on the interim body; each becomes its own file as widgets land. */
import { StagePage } from './StagePage';

export function WalletsPage() {
  return (
    <StagePage
      title="Wallets"
      description="Balances derived from the ledger, transfers and credit utilisation."
    />
  );
}
export function TransactionsPage() {
  return (
    <StagePage
      title="Transactions"
      description="Every entry, with the model's category and how sure it is."
    />
  );
}
export function BudgetsPage() {
  return (
    <StagePage
      title="Budgets"
      description="Where each budget stands, and where it is likely to end the month."
    />
  );
}
export function GoalsPage() {
  return <StagePage title="Goals" description="Progress toward what you are saving for." />;
}
export function RecurringPage() {
  return (
    <StagePage
      title="Recurring"
      description="Subscriptions and bills the detector found, for you to confirm."
    />
  );
}
export function AnalyticsPage() {
  return (
    <StagePage
      title="Analytics"
      description="Where money comes from and where it goes, over time."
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
