import { Command } from 'cmdk';
import { FlaskConical, LogOut, Moon, Plus, Search, Sun } from 'lucide-react';
import { useDeferredValue, useEffect, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router';
import { toast } from 'sonner';

import { errorMessage } from '../components/layout/states';
import { toggleTheme, useTheme } from '../design/useTheme';
import { logout } from '../lib/api/client';
import { useSession } from '../lib/api/session';
import { formatMoney } from '../lib/money';
import { useSimulateDemo, useTransactions } from '../lib/queries';
import { navItemsFor } from './nav';
import { useShell } from './ShellContext';

const TXN_PREFIX = 'txn:';

/** Server results are already matched by the API; only static items go through cmdk's filter. */
function filter(value: string, search: string, keywords?: string[]): number {
  if (value.startsWith(TXN_PREFIX)) return 1;
  const haystack = `${value} ${(keywords ?? []).join(' ')}`.toLowerCase();
  return search
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word))
    ? 1
    : 0;
}

function Item({
  value,
  keywords,
  icon,
  children,
  hint,
  onSelect,
}: {
  value: string;
  keywords?: string[];
  icon?: ReactNode;
  children: ReactNode;
  hint?: ReactNode;
  onSelect: () => void;
}) {
  return (
    <Command.Item
      value={value}
      keywords={keywords}
      onSelect={onSelect}
      className="flex h-11 cursor-default items-center gap-3 rounded-sm px-3 text-body-sm text-ink outline-none select-none data-[selected=true]:bg-surface-2 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-ink-muted"
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {hint}
    </Command.Item>
  );
}

const group =
  'px-2 pb-2 [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pt-3 [&_[cmdk-group-heading]]:pb-1.5 [&_[cmdk-group-heading]]:text-caption [&_[cmdk-group-heading]]:text-ink-muted';

export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const { openAddTransaction } = useShell();
  const { user } = useSession();
  const theme = useTheme();
  const simulate = useSimulateDemo();
  const [search, setSearch] = useState('');
  const query = useDeferredValue(search.trim());
  const searching = open && query.length >= 2;
  const txns = useTransactions({ search: query, limit: 6 }, { enabled: searching });
  const results = searching ? (txns.data?.pages[0]?.items ?? []) : [];

  useEffect(() => {
    if (!open) setSearch('');
  }, [open]);

  const run = (fn: () => void) => () => {
    onOpenChange(false);
    fn();
  };

  return (
    <Command.Dialog
      open={open}
      onOpenChange={onOpenChange}
      label="Command palette"
      filter={filter}
      loop
      vimBindings={false}
      overlayClassName="fixed inset-0 z-40 bg-scrim data-[state=open]:animate-fade-in"
      contentClassName="glass fixed top-[12vh] left-1/2 z-50 w-[min(92vw,600px)] -translate-x-1/2 overflow-hidden rounded-lg border border-hairline shadow-overlay data-[state=open]:animate-pop-in"
    >
      <div className="flex items-center gap-3 border-b border-hairline px-4">
        <Search className="size-4 shrink-0 text-ink-muted" aria-hidden />
        <Command.Input
          value={search}
          onValueChange={setSearch}
          placeholder="Search pages, actions or transactions…"
          className="h-14 w-full bg-transparent text-body text-ink outline-none placeholder:text-ink-muted"
        />
      </div>
      <Command.List className="max-h-[min(60vh,440px)] overflow-y-auto overscroll-contain py-1">
        <Command.Empty className="px-4 py-8 text-center text-body-sm text-ink-muted">
          {searching && txns.isFetching ? 'Searching…' : 'No matches.'}
        </Command.Empty>

        <Command.Group heading="Go to" className={group}>
          {navItemsFor(user).map((item) => (
            <Item
              key={item.to}
              value={item.label}
              keywords={item.keywords}
              icon={<item.icon aria-hidden />}
              onSelect={run(() => navigate(item.to))}
            >
              {item.label}
            </Item>
          ))}
        </Command.Group>

        <Command.Group heading="Actions" className={group}>
          <Item
            value="Add transaction"
            keywords={['new', 'expense', 'income', 'record']}
            icon={<Plus aria-hidden />}
            onSelect={run(openAddTransaction)}
          >
            Add transaction
          </Item>
          <Item
            value={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            keywords={['theme', 'appearance', 'mode']}
            icon={theme === 'dark' ? <Sun aria-hidden /> : <Moon aria-hidden />}
            onSelect={run(toggleTheme)}
          >
            {theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          </Item>
          {import.meta.env.DEV ? (
            <Item
              value="Simulate 7 days of demo data"
              keywords={['demo', 'simulator', 'seed']}
              icon={<FlaskConical aria-hidden />}
              onSelect={run(() =>
                toast.promise(
                  simulate.mutateAsync({
                    days: 7,
                    persona: 'balanced',
                    // A fresh seed per run, so repeated runs add new data instead of duplicates.
                    seed: Math.floor(Date.now() / 1000) % 1_000_000,
                  }),
                  {
                    loading: 'Simulating 7 days…',
                    // Rows are stored; the import watcher's progress toast takes over from here.
                    success: (r) =>
                      r.imported_rows > 0
                        ? `Added ${r.imported_rows} simulated transactions; categorising…`
                        : `Nothing new: ${r.duplicates_skipped} already present`,
                    error: (e) => errorMessage(e),
                  },
                ),
              )}
            >
              Simulate 7 days of demo data
            </Item>
          ) : null}
          <Item
            value="Sign out"
            keywords={['logout', 'log out']}
            icon={<LogOut aria-hidden />}
            onSelect={run(() => void logout())}
          >
            Sign out
          </Item>
        </Command.Group>

        {results.length > 0 ? (
          <Command.Group heading="Transactions" className={group}>
            {results.map((t) => (
              <Item
                key={t.id}
                value={`${TXN_PREFIX}${t.id}`}
                onSelect={run(() => navigate(`/transactions?search=${encodeURIComponent(query)}`))}
                hint={
                  <span
                    className={`num text-body-sm ${t.type === 'income' ? 'text-income' : 'text-ink'}`}
                  >
                    {formatMoney(t.type === 'expense' ? -t.amount_minor : t.amount_minor, {
                      sign: t.type === 'income' ? 'always' : 'auto',
                    })}
                  </span>
                }
              >
                {t.merchant_raw ?? t.description ?? 'Transaction'}
                <span className="ml-2 text-caption text-ink-muted">
                  {new Date(t.occurred_at).toLocaleDateString('en-IN', {
                    day: 'numeric',
                    month: 'short',
                  })}
                </span>
              </Item>
            ))}
          </Command.Group>
        ) : null}
      </Command.List>
    </Command.Dialog>
  );
}
