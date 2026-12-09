import { LogOut, Moon, Sun } from 'lucide-react';

import { PageHeader } from '../components/layout/PageHeader';
import { ErrorState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { SegmentedControl } from '../components/ui/segmented';
import { setTheme, type Theme } from '../design/theme';
import { useTheme } from '../design/useTheme';
import { logout } from '../lib/api/client';
import { useMe } from '../lib/queries';

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 py-4 sm:flex-row sm:items-center sm:justify-between">
      <dt className="text-body-sm text-ink-muted">{label}</dt>
      <dd className="text-body text-ink">{children}</dd>
    </div>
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
      </div>
    </>
  );
}
