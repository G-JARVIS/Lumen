import { fmtDay } from '../../lib/format';
import type { AuditEntry, AuditLog } from '../../lib/queries';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, SkeletonLines, type Loadable } from '../ui/panel';

const ACTION: Record<string, string> = {
  'feedback.submitted': 'Category corrected',
  'feedback.undone': 'Correction undone',
  'model.retrain_requested': 'Retrain requested',
  'model.rollback_requested': 'Rollback requested',
  'model.registered': 'First model registered',
  'model.promoted': 'Model promoted',
  'model.rejected': 'Model rejected',
  'model.restored': 'Model rolled back',
  'demo.seeded': 'Demo data created',
  'demo.reset': 'Demo data reset',
  'wallet.created': 'Wallet created',
  'wallet.archived': 'Wallet archived',
  'wallet.restored': 'Wallet restored',
  'wallet.transferred': 'Money moved between wallets',
  'auth.login_failed': 'Sign-in failed',
};

const ACTOR: Record<string, string> = {
  user: 'You',
  anonymous: 'Not signed in',
  operator: 'Operator',
  trainer: 'Trainer',
};

/** The metadata worth reading; ids stay in the API. */
function detail({ metadata: m }: AuditEntry): string {
  const parts: string[] = [];
  if (m.registry_version) parts.push(`version ${m.registry_version}`);
  if (m.suggested_label && m.label) parts.push(`${m.suggested_label} to ${m.label}`);
  if (m.feedback_rows !== undefined) parts.push(`${m.feedback_rows} corrections sent`);
  if (m.deleted_rows) parts.push(`${m.deleted_rows} rows replaced`);
  if (m.reason) parts.push(String(m.reason));
  return parts.join(', ');
}

/** The newest audit entries: read-only, as the API has no way to change one. */
export function AuditLogPanel(state: Loadable<AuditLog>) {
  return (
    <Panel
      level={3}
      title="Audit log"
      description="Who changed what, and when. Entries can be added but not edited or deleted, and never contain passwords or amounts."
    >
      <LoadState
        state={state}
        errorTitle="The audit log could not be loaded"
        skeleton={<SkeletonLines lines={5} />}
        isEmpty={(d) => d.entries.length === 0}
        empty={
          <EmptyState
            illustration="ledger"
            title="Nothing recorded yet"
            body="Corrections, wallet changes and model decisions will be listed here."
          />
        }
      >
        {(d) => (
          <ol
            aria-label="Audit entries, newest first"
            tabIndex={0}
            className="max-h-[420px] divide-y divide-hairline overflow-y-auto"
          >
            {d.entries.map((e) => {
              const more = detail(e);
              return (
                <li
                  key={e.id}
                  className="grid grid-cols-1 gap-x-6 gap-y-0.5 py-3 text-body-sm sm:grid-cols-[10.5rem_minmax(0,1fr)_auto]"
                >
                  <time dateTime={e.at} className="num text-ink-muted">
                    {fmtDay(new Date(e.at), 'd MMM yyyy, HH:mm')}
                  </time>
                  <span className="min-w-0 break-words">
                    <span className="font-medium text-ink">{ACTION[e.action] ?? e.action}</span>
                    {more ? <span className="text-ink-muted"> · {more}</span> : null}
                    <span className="block text-caption text-ink-muted">
                      Request{' '}
                      <span className="font-mono break-all">
                        {e.request_id ?? 'none (background job)'}
                      </span>
                    </span>
                  </span>
                  <span className="text-ink-muted">{ACTOR[e.actor] ?? e.actor}</span>
                </li>
              );
            })}
          </ol>
        )}
      </LoadState>
    </Panel>
  );
}
