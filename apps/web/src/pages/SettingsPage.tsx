import { subDays } from 'date-fns';
import { History, LogOut, Moon, Pause, Play, Sparkles, Sun } from 'lucide-react';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';

import { PageHeader } from '../components/layout/PageHeader';
import { ErrorState, errorMessage } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { Field } from '../components/ui/field';
import { Input } from '../components/ui/input';
import { SegmentedControl } from '../components/ui/segmented';
import { setTheme, type Theme } from '../design/theme';
import { useTheme } from '../design/useTheme';
import { logout } from '../lib/api/client';
import { dayParam } from '../lib/dates';
import {
  isImportRunning,
  useActiveImports,
  useChangePassword,
  useDeleteAccount,
  useImportBatch,
  useMe,
  useReplayAccuracy,
  useReplayDays,
  useReplayStream,
  useReplayTick,
  useSimulateDemo,
  useStartReplayStream,
  useStopReplayStream,
} from '../lib/queries';
import { importProgressLabel } from '../shell/ImportWatcher';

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
function ImportProgress({ batchId }: { batchId: string }) {
  const batch = useImportBatch(batchId);
  const b = batch.data;
  if (!b) return null;
  const running = isImportRunning(b);
  const total = Math.max(b.imported_rows, 1);
  return (
    <div className="mt-4 max-w-md">
      <div
        role="progressbar"
        aria-label="Import progress"
        aria-valuemin={0}
        aria-valuemax={b.imported_rows}
        aria-valuenow={b.processed_rows}
        className="h-2 overflow-hidden rounded-full bg-surface-2"
      >
        <div
          className="h-full rounded-full bg-accent-mark transition-[width] duration-300 motion-reduce:transition-none"
          style={{ width: `${Math.round((b.processed_rows * 100) / total)}%` }}
        />
      </div>
      <p className="mt-2 text-body-sm text-ink-muted" aria-live="polite">
        {running
          ? importProgressLabel(b)
          : b.status === 'completed'
            ? `Done: ${b.imported_rows.toLocaleString('en-IN')} transactions categorised and analysed.`
            : (b.errors?.[0] ?? 'The import could not be processed.')}
      </p>
    </div>
  );
}

type Persona = 'balanced' | 'stretched';

/** Which simulated household to generate. Its opening balances apply only to wallets it creates. */
function PersonaPicker({ value, onChange }: { value: Persona; onChange: (p: Persona) => void }) {
  return (
    <div className="mt-4">
      <SegmentedControl<Persona>
        aria-label="Household"
        value={value}
        onValueChange={onChange}
        options={[
          { value: 'balanced', label: 'Balanced' },
          { value: 'stretched', label: 'Stretched budget' },
        ]}
      />
      <p className="mt-1.5 max-w-prose text-caption text-ink-muted" aria-live="polite">
        {value === 'balanced'
          ? 'Saves part of every salary and keeps its wallets topped up.'
          : 'Spends more than it earns, so some wallets end up overdrawn.'}{' '}
        Opening balances are set only when the wallets are first created.
      </p>
    </div>
  );
}

function DemoData() {
  const simulate = useSimulateDemo();
  const [persona, setPersona] = useState<Persona>('balanced');
  const [batchId, setBatchId] = useState<string | null>(null);
  const running = useActiveImports().length > 0;
  const run = (days: number) =>
    simulate.mutate(
      // Ends yesterday: the simulator fills whole days, so a run ending today would write rows
      // later than now.
      { days, persona, seed: 42, start_date: dayParam(subDays(new Date(), days)) },
      {
        onSuccess: (r) => {
          if (r.imported_rows > 0) setBatchId(r.batch.id);
          else toast.success(`Nothing new: all ${r.duplicates_skipped} transactions already there`);
        },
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
      <PersonaPicker value={persona} onChange={setPersona} />
      <div className="mt-4 flex flex-wrap gap-2">
        {[30, 90].map((days) => (
          <Button
            key={days}
            variant={days === 90 ? 'primary' : 'secondary'}
            loading={simulate.isPending && simulate.variables?.days === days}
            disabled={simulate.isPending || running}
            onClick={() => run(days)}
          >
            <Sparkles aria-hidden />
            Simulate {days} days
          </Button>
        ))}
      </div>
      {batchId ? <ImportProgress batchId={batchId} /> : null}
    </section>
  );
}

function ChangePasswordForm() {
  const change = useChangePassword();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const tooShort = next.length > 0 && next.length < 8;
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    change.mutate(
      { current_password: current, new_password: next },
      {
        onSuccess: () => {
          setCurrent('');
          setNext('');
          toast.success('Password changed. Other sessions were signed out.');
        },
        onError: (err) => toast.error(errorMessage(err)),
      },
    );
  };
  return (
    <form onSubmit={submit} className="mt-4 flex max-w-md flex-col gap-4" noValidate>
      <Field label="Current password">
        <Input
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </Field>
      <Field
        label="New password"
        hint="At least 8 characters"
        error={tooShort ? 'Use at least 8 characters' : undefined}
      >
        <Input
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
        />
      </Field>
      <Button
        type="submit"
        variant="secondary"
        loading={change.isPending}
        disabled={!current || next.length < 8}
      >
        Change password
      </Button>
    </form>
  );
}

function DeleteAccountForm() {
  const remove = useDeleteAccount();
  const [password, setPassword] = useState('');
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    remove.mutate(
      { password },
      {
        onSuccess: () => void logout(),
        onError: (err) => toast.error(errorMessage(err)),
      },
    );
  };
  return (
    <form onSubmit={submit} className="mt-6 flex max-w-md flex-col gap-4" noValidate>
      <h3 className="text-h3 font-semibold">Delete account</h3>
      <p className="text-body-sm text-ink-muted">
        Permanently deletes your account, wallets, transactions and every other record. This cannot
        be undone.
      </p>
      <Field label="Confirm with your password">
        <Input
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </Field>
      <Button type="submit" variant="danger" loading={remove.isPending} disabled={!password}>
        Delete my account
      </Button>
    </form>
  );
}

const BAND_LABEL: Record<string, string> = {
  auto_apply: 'Auto-applied',
  review: 'Sent to review',
  suggest_only: 'Suggestion only',
};

/** Polls the live replay while it runs: each tick ingests the rows that have fallen due. */
function useLiveReplayPolling(active: boolean) {
  const tick = useReplayTick();
  const { mutate } = tick;
  useEffect(() => {
    if (!active) return;
    mutate();
    const id = window.setInterval(() => mutate(), 5000);
    return () => window.clearInterval(id);
  }, [active, mutate]);
}

/**
 * Demo account only: replays rows from the held-out evaluation splits (never training data) on a
 * simulated timeline. Their true categories never reach the app; they only score the categoriser.
 */
function ReplayData() {
  const replay = useReplayDays();
  const [persona, setPersona] = useState<Persona>('balanced');
  const stream = useReplayStream(true);
  const start = useStartReplayStream();
  const stop = useStopReplayStream();
  const accuracy = useReplayAccuracy(true);
  const [batchId, setBatchId] = useState<string | null>(null);
  const running = useActiveImports().length > 0;
  const live = stream.data?.active ?? false;
  useLiveReplayPolling(live);

  const run = (days: number) =>
    replay.mutate(
      { days, persona, seed: 42 },
      {
        onSuccess: (r) => {
          if (r.batch && r.imported_rows > 0) setBatchId(r.batch.id);
          else toast.success(`Nothing new: all ${r.duplicates_skipped} rows already replayed`);
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );

  return (
    <section
      aria-labelledby="replay-h"
      className="rounded-md border border-hairline bg-surface p-6 lg:col-span-2"
    >
      <h2 id="replay-h" className="font-display text-h2">
        Replay held-out data
      </h2>
      <p className="mt-1 max-w-prose text-body-sm text-ink-muted">
        Simulated and replayed: amounts, dates and accounts come from the simulator; about 80% of
        the transaction text does too, and the rest comes from public datasets. The categoriser was
        never trained on any of it. The true categories stay hidden from the app and are used only
        to measure accuracy below.
      </p>
      <PersonaPicker value={persona} onChange={setPersona} />
      <div className="mt-4 flex flex-wrap gap-2">
        {[30, 60].map((days) => (
          <Button
            key={days}
            variant={days === 60 ? 'primary' : 'secondary'}
            loading={replay.isPending && replay.variables?.days === days}
            disabled={replay.isPending || running}
            onClick={() => run(days)}
          >
            <History aria-hidden />
            Replay {days} days
          </Button>
        ))}
        {live ? (
          <Button variant="secondary" loading={stop.isPending} onClick={() => stop.mutate()}>
            <Pause aria-hidden />
            Stop live feed
          </Button>
        ) : (
          <Button
            variant="secondary"
            loading={start.isPending}
            onClick={() =>
              start.mutate(
                { rows_per_minute: 6, seed: 7 },
                { onError: (e) => toast.error(errorMessage(e)) },
              )
            }
          >
            <Play aria-hidden />
            Start live feed
          </Button>
        )}
      </div>
      {live && stream.data ? (
        <p className="mt-2 text-body-sm text-ink-muted" aria-live="polite">
          Live feed: {stream.data.cursor} of {stream.data.total_rows} rows,{' '}
          {stream.data.rows_per_minute} a minute.
        </p>
      ) : null}
      {batchId ? <ImportProgress batchId={batchId} /> : null}
      {accuracy.data && accuracy.data.scored_rows > 0 ? (
        <table className="mt-6 w-full max-w-xl text-body-sm">
          <caption className="mb-2 text-left text-ink-muted">
            Online accuracy against the hidden labels ({accuracy.data.scored_rows} rows, first
            prediction per row)
          </caption>
          <thead>
            <tr className="text-left text-ink-muted">
              <th className="py-1 font-normal">Model</th>
              <th className="py-1 font-normal">Band</th>
              <th className="py-1 text-right font-normal">Rows</th>
              <th className="py-1 text-right font-normal">Accuracy</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {accuracy.data.bands.map((b) => (
              <tr key={`${b.model_version}-${b.band}`} className="border-t border-hairline">
                <td className="py-1">{b.model_version}</td>
                <td className="py-1">{BAND_LABEL[b.band] ?? b.band}</td>
                <td className="py-1 text-right">{b.rows}</td>
                <td className="py-1 text-right">
                  {b.accuracy === null || b.accuracy === undefined
                    ? '—'
                    : `${Math.round(b.accuracy * 100)}%`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  );
}

function Security({ isDemo }: { isDemo: boolean }) {
  return (
    <section
      aria-labelledby="security-h"
      className="rounded-md border border-hairline bg-surface p-6"
    >
      <h2 id="security-h" className="font-display text-h2">
        Security
      </h2>
      {isDemo ? (
        <p className="mt-2 max-w-prose text-body-sm text-ink-muted">
          This is the shared demo account, so its password can’t be changed and it can’t be deleted.
          An administrator resets it to its starting state.
        </p>
      ) : (
        <>
          <ChangePasswordForm />
          <DeleteAccountForm />
        </>
      )}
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
        {me.data ? <Security isDemo={me.data.is_demo ?? false} /> : null}
        {me.data?.is_demo ? <ReplayData /> : null}
        {import.meta.env.DEV ? <DemoData /> : null}
      </div>
    </>
  );
}
