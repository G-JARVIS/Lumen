import { subDays } from 'date-fns';
import { LogOut, Moon, Sparkles, Sun } from 'lucide-react';
import { toast } from 'sonner';

import { PageHeader } from '../components/layout/PageHeader';
import { ErrorState, errorMessage } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { SegmentedControl } from '../components/ui/segmented';
import { setTheme, type Theme } from '../design/theme';
import { useTheme } from '../design/useTheme';
import { logout } from '../lib/api/client';
import { dayParam } from '../lib/dates';
import { useMe, useSimulateDemo } from '../lib/queries';

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 py-4 sm:flex-row sm:items-center sm:justify-between">
      <dt className="text-body-sm text-ink-muted">{label}</dt>
      <dd className="text-body text-ink">{children}</dd>
    </div>
  );
}

/**
 * Dev builds only: fills the account through the `simulator` TransactionSource (POST /demo/simulate)
 * so every page has real, server-computed data to show. Idempotent per seed: a repeat run skips
 * duplicates.
 */
function DemoData() {
  const simulate = useSimulateDemo();
  const run = (days: number) =>
    simulate.mutate(
      // Ends yesterday: the simulator fills whole days, so a run ending today would write rows
      // later than now.
      { days, persona: 'salaried', seed: 42, start_date: dayParam(subDays(new Date(), days)) },
      {
        onSuccess: (r) =>
          toast.success(
            `Imported ${r.imported_rows} transactions` +
              (r.duplicates_skipped ? ` (${r.duplicates_skipped} already there)` : ''),
          ),
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  return (
    <section
      aria-labelledby="demo-h"
      className="rounded-md border border-hairline bg-surface p-6 lg:col-span-2"
    >
      <h2 id="demo-h" className="font-display text-h2">
        Demo data
      </h2>
      <p className="mt-1 max-w-prose text-body-sm text-ink-muted">
        Development builds only. Generates realistic transactions up to yesterday with the simulator
        source; the categoriser, forecasts and insights then run on them like any other data.
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        {[30, 90].map((days) => (
          <Button
            key={days}
            variant={days === 90 ? 'primary' : 'secondary'}
            loading={simulate.isPending && simulate.variables?.days === days}
            disabled={simulate.isPending}
            onClick={() => run(days)}
          >
            <Sparkles aria-hidden />
            Simulate {days} days
          </Button>
        ))}
      </div>
    </section>
  );
}

export default function SettingsPage() {
  const me = useMe();
  const theme = useTheme();

  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid gap-6 lg:grid-cols-2">
        <section
          aria-labelledby="account-h"
          className="rounded-md border border-hairline bg-surface p-6"
        >
          <h2 id="account-h" className="font-display text-h2">
            Account
          </h2>
          {me.isPending ? (
            <div className="mt-4 flex flex-col gap-3" aria-busy="true">
              <div className="skeleton h-6 rounded-xs" />
              <div className="skeleton h-6 rounded-xs" />
            </div>
          ) : me.isError ? (
            <ErrorState
              className="mt-4 border-0 p-0"
              title="Couldn't load your account"
              error={me.error}
              onRetry={() => void me.refetch()}
            />
          ) : (
            <dl className="mt-2 divide-y divide-hairline">
              <Row label="Name">{me.data.full_name || '—'}</Row>
              <Row label="Email">{me.data.email}</Row>
              <Row label="Member since">
                {new Date(me.data.created_at).toLocaleDateString('en-IN', {
                  day: 'numeric',
                  month: 'long',
                  year: 'numeric',
                })}
              </Row>
            </dl>
          )}
          <Button className="mt-4" variant="danger" onClick={() => void logout()}>
            <LogOut aria-hidden />
            Sign out
          </Button>
        </section>

        <section
          aria-labelledby="appearance-h"
          className="rounded-md border border-hairline bg-surface p-6"
        >
          <h2 id="appearance-h" className="font-display text-h2">
            Appearance
          </h2>
          <p className="mt-1 text-body-sm text-ink-muted">Saved on this device.</p>
          <SegmentedControl<Theme>
            aria-label="Theme"
            className="mt-4"
            value={theme}
            onValueChange={(t) => setTheme(t)}
            options={[
              {
                value: 'light',
                label: (
                  <span className="flex items-center gap-2">
                    <Sun className="size-4" aria-hidden />
                    Light
                  </span>
                ),
              },
              {
                value: 'dark',
                label: (
                  <span className="flex items-center gap-2">
                    <Moon className="size-4" aria-hidden />
                    Dark
                  </span>
                ),
              },
            ]}
          />
        </section>
        {import.meta.env.DEV ? <DemoData /> : null}
      </div>
    </>
  );
}
