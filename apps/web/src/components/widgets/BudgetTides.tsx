import { CircleAlert, CircleCheck, TrendingUp, TriangleAlert } from 'lucide-react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import { StaggerItem } from '../../motion';
import { EmptyState } from '../layout/states';
import { Chip } from '../ui/chip';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { Hint } from '../ui/overlays';

type Budget = components['schemas']['BudgetStatusResponse'];
type Risk = components['schemas']['BudgetRiskItemResponse'];

export type TideStatus = 'over' | 'likely-over' | 'near' | 'on-track';

/**
 * Ledger facts outrank forecasts: spending past the budget is "Over budget" whatever the model
 * says. Otherwise the model's high risk reads "Likely over", and 80% used or medium risk "Near limit".
 */
export function tideStatus(b: Budget, r?: Risk): TideStatus {
  if (b.alert_level === 'exceeded_100') return 'over';
  if (r?.risk_level === 'high') return 'likely-over';
  if (b.alert_level === 'warning_80' || r?.risk_level === 'medium') return 'near';
  return 'on-track';
}

const STATUS = {
  over: { label: 'Over budget', tone: 'expense', icon: CircleAlert },
  'likely-over': { label: 'Likely over', tone: 'caution', icon: TrendingUp },
  near: { label: 'Near limit', tone: 'caution', icon: TriangleAlert },
  'on-track': { label: 'On track', tone: 'income', icon: CircleCheck },
} as const;

const pct = (v: number, max: number) => `${Math.min(Math.max((v / max) * 100, 0), 100)}%`;
const rupees = (m: number) => formatMoney(m, { paise: 'never' });

/** The month-end projection as a range; a collapsed range reads "about X", never a certainty. */
export function likelyRange(r: Risk): string {
  const lo = rupees(r.projected_p10_minor);
  const hi = rupees(r.projected_p90_minor);
  return lo === hi ? `Likely about ${lo}` : `Likely ${lo}–${hi}`;
}

type RiskStatus = components['schemas']['MlBudgetRiskResponse']['status'];

/** Hint for the month-end estimate: where the numbers come from (ADR-0015). */
export function riskHint(r: Risk, status: RiskStatus = 'ready'): string {
  const base = `Model estimate from ${r.remaining_days} days left in the month`;
  if (status === 'computing')
    return `${base}, from your 28-day average while the full forecast is computed.`;
  if (status === 'stale') return `${base}, from the previous forecast; an update is on its way.`;
  return `${base}${r.low_data_confidence ? ', with limited history' : ''}.`;
}

function Tide({
  budget: b,
  risk: r,
  riskStatus,
}: {
  budget: Budget;
  risk?: Risk;
  riskStatus?: RiskStatus;
}) {
  const status = tideStatus(b, r);
  const s = STATUS[status];
  const Icon = s.icon;
  const limit = b.effective_amount_minor;
  const scale = Math.max(limit, b.spent_minor, r?.projected_p90_minor ?? 0) * 1.08 || 1;
  const name = b.category_name ?? 'Uncategorised';

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <p className="truncate text-body-sm font-medium text-ink">{name}</p>
        <Chip tone={s.tone}>
          <Icon aria-hidden />
          {s.label}
        </Chip>
      </div>

      <div className="relative h-5" aria-hidden>
        {/* Track and spent-so-far (ledger fact). */}
        <div className="absolute inset-x-0 top-1/2 h-2 -translate-y-1/2 rounded-full bg-surface-2" />
        <div
          className={cn(
            'absolute top-1/2 left-0 h-2 -translate-y-1/2 rounded-full',
            status === 'over' ? 'bg-expense-mark' : 'bg-ink-muted',
          )}
          style={{ width: pct(b.spent_minor, scale) }}
        />
        {/* Forecast: likely month-end range (aurora band) and the central estimate (AI mark). */}
        {r ? (
          <div data-ai="">
            <div
              className="aurora-fill absolute top-1/2 h-3.5 -translate-y-1/2 rounded-full opacity-[var(--aurora-band-opacity)]"
              style={{
                left: pct(r.projected_p10_minor, scale),
                width: `calc(${pct(r.projected_p90_minor, scale)} - ${pct(r.projected_p10_minor, scale)})`,
              }}
            />
            <div
              className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-ai-mark"
              style={{ left: pct(r.projected_p50_minor, scale) }}
            />
          </div>
        ) : null}
        {/* Budget limit tick. */}
        <div
          className="absolute inset-y-0 w-0.5 -translate-x-1/2 rounded-full bg-ink"
          style={{ left: pct(limit, scale) }}
        />
      </div>

      <p className="num flex flex-wrap justify-between gap-x-3 text-caption text-ink-muted">
        <span>
          <span className="font-medium text-ink">{rupees(b.spent_minor)}</span> of {rupees(limit)}
          {b.remaining_minor < 0
            ? ` · ${rupees(-b.remaining_minor)} over`
            : ` · ${rupees(b.remaining_minor)} left`}
        </span>
        {r ? (
          <Hint content={riskHint(r, riskStatus)}>
            <span tabIndex={0} className="text-ai">
              {likelyRange(r)} by month end
              {riskStatus === 'stale'
                ? ' (updating)'
                : r.low_data_confidence
                  ? ' (limited data)'
                  : ''}
            </span>
          </Hint>
        ) : null}
      </p>
    </div>
  );
}

interface BudgetTidesProps extends Loadable<Budget[]> {
  /** Budget risk is a separate model call; tides render without it while it loads or if it fails. */
  risks?: Risk[];
  /** Whether those estimates come from the current stored forecast (see riskHint). */
  riskStatus?: RiskStatus;
}

export function BudgetTides({ risks, riskStatus, ...state }: BudgetTidesProps) {
  const byBudget = new Map((risks ?? []).map((r) => [r.budget_id, r]));
  return (
    <Panel
      title="Budget tides"
      description="Spent so far, the limit, and where the month is likely to land."
      action={
        risks?.length && state.data?.length ? (
          <span className="flex items-center gap-3 text-caption text-ink-muted" aria-hidden>
            <span className="flex items-center gap-1.5">
              <span className="h-3 w-0.5 rounded-full bg-ink" /> Limit
            </span>
            <span className="flex items-center gap-1.5">
              <span className="size-2 rounded-full bg-ai-mark" /> Likely
            </span>
          </span>
        ) : null
      }
    >
      <LoadState
        state={state}
        errorTitle="Budgets could not be loaded"
        skeleton={
          <div className="flex flex-col gap-6">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex flex-col gap-2">
                <Skeleton className="h-4 w-28" />
                <Skeleton className="h-2 w-full rounded-full" />
                <Skeleton className="h-3 w-40" />
              </div>
            ))}
          </div>
        }
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="No budgets this month"
            body="Set a monthly limit for a category to see how the month is tracking."
          />
        }
      >
        {(budgets) => (
          <ul className="flex flex-col gap-5">
            {budgets.map((b, i) => (
              <StaggerItem as="li" key={b.id} index={i}>
                <Tide budget={b} risk={byBudget.get(b.id)} riskStatus={riskStatus} />
              </StaggerItem>
            ))}
          </ul>
        )}
      </LoadState>
    </Panel>
  );
}
