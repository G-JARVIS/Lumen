import { subDays } from 'date-fns';
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router';

import { PageHeader } from '../components/layout/PageHeader';
import { DateRangePicker } from '../components/ui/date-range-picker';
import { fromQuery } from '../components/ui/panel';
import { CategoryDonut } from '../components/widgets/CategoryDonut';
import { HeatCalendar } from '../components/widgets/HeatCalendar';
import { MoneyRiver } from '../components/widgets/MoneyRiver';
import { SpendingTrend } from '../components/widgets/SpendingTrend';
import { dayParam, toDayRange, toInstantRange, type DayRange } from '../lib/dates';
import {
  useCategoryBreakdown,
  useDailyTotals,
  useMoneyFlows,
  useMonthlyTrend,
} from '../lib/queries';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** /analytics/daily and /analytics/flows accept at most 400 days. */
const MAX_DAYS = 366;

export default function AnalyticsPage() {
  const navigate = useNavigate();
  const today = useMemo(() => new Date(), []);
  const [range, setRange] = useState<DayRange>({ from: subDays(today, 29), to: today });

  const flows = useMoneyFlows(toDayRange(range));
  const daily = useDailyTotals(toDayRange(range));
  const breakdown = useCategoryBreakdown({ type: 'expense', ...toInstantRange(range) });
  const trend = useMonthlyTrend({ months: 12 });

  const toTransactions = (patch: Record<string, string>) => {
    const p = new URLSearchParams({ from: dayParam(range.from), to: dayParam(range.to), ...patch });
    navigate(`/transactions?${p}`);
  };

  return (
    <>
      <PageHeader
        title="Analytics"
        description="Where money comes from and where it goes. Transfers between your own wallets are left out."
        actions={
          <DateRangePicker
            value={range}
            onValueChange={setRange}
            today={today}
            maxDays={MAX_DAYS}
          />
        }
      />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 [&>*]:min-w-0">
        <div className="lg:col-span-12">
          <MoneyRiver
            {...fromQuery(flows)}
            onSelectNode={(n) => {
              if (n.kind === 'wallet' && n.ref_id) toTransactions({ wallet: n.ref_id });
              else if (n.ref_id) toTransactions({ category: n.ref_id, type: n.kind });
              else toTransactions({ type: n.kind });
            }}
          />
        </div>
        <div className="lg:col-span-5">
          <HeatCalendar
            {...fromQuery(daily)}
            onSelectDay={(day) => toTransactions({ from: day, to: day, type: 'expense' })}
          />
        </div>
        <div className="lg:col-span-7">
          <CategoryDonut
            {...fromQuery(breakdown)}
            onSelectCategory={(s) =>
              UUID.test(s.key)
                ? toTransactions({ category: s.key, type: 'expense' })
                : toTransactions({ type: 'expense' })
            }
          />
        </div>
        <div className="lg:col-span-12">
          <SpendingTrend {...fromQuery(trend)} />
        </div>
      </div>
    </>
  );
}
