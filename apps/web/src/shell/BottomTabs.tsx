import { Ellipsis, Plus } from 'lucide-react';
import { useState } from 'react';
import { NavLink, useLocation } from 'react-router';

import { SlideOver } from '../components/ui/sheet';
import { useSession } from '../lib/api/session';
import { cn } from '../lib/cn';
import { MOBILE_TABS, NAV_ITEMS, navItemsFor } from './nav';
import { useShell } from './ShellContext';

const tabClass = (active: boolean) =>
  cn(
    'flex h-full flex-1 flex-col items-center justify-center gap-1 text-caption font-medium',
    active ? 'text-accent-text' : 'text-ink-muted',
  );

/** Phone navigation (< 640px): Home, Transactions, Add, Insights, More. */
export function BottomTabs() {
  const { openAddTransaction } = useShell();
  const { user } = useSession();
  const [moreOpen, setMoreOpen] = useState(false);
  const { pathname } = useLocation();
  const tabs = MOBILE_TABS.map((to) => NAV_ITEMS.find((n) => n.to === to)!);
  const more = navItemsFor(user).filter(
    (n) => !MOBILE_TABS.includes(n.to as (typeof MOBILE_TABS)[number]),
  );
  const moreActive = more.some((n) => pathname.startsWith(n.to));

  const tab = (item: (typeof tabs)[number]) => (
    <NavLink
      key={item.to}
      to={item.to}
      end={item.to === '/'}
      className={({ isActive }) => tabClass(isActive)}
    >
      <item.icon className="size-5" aria-hidden />
      {item.to === '/' ? 'Home' : item.label}
    </NavLink>
  );

  return (
    <>
      <nav
        aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-hairline bg-surface pb-[env(safe-area-inset-bottom)] sm:hidden"
      >
        <div className="flex h-16 items-stretch">
          {tab(tabs[0])}
          {tab(tabs[1])}
          <div className="flex flex-1 items-center justify-center">
            <button
              type="button"
              onClick={openAddTransaction}
              aria-label="Add transaction"
              className="grid size-12 place-items-center rounded-full bg-accent text-on-accent transition-transform duration-[var(--dur-instant)] active:scale-[var(--press)]"
            >
              <Plus className="size-6" aria-hidden />
            </button>
          </div>
          {tab(tabs[2])}
          <button
            type="button"
            className={tabClass(moreActive)}
            onClick={() => setMoreOpen(true)}
            aria-haspopup="dialog"
          >
            <Ellipsis className="size-5" aria-hidden />
            More
          </button>
        </div>
      </nav>

      <SlideOver open={moreOpen} onOpenChange={setMoreOpen} title="More">
        <ul className="-mx-2 flex flex-col">
          {more.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                onClick={() => setMoreOpen(false)}
                className={({ isActive }) =>
                  cn(
                    'flex h-12 items-center gap-3 rounded-sm px-3 text-body font-medium',
                    isActive ? 'bg-accent-soft text-accent-text' : 'text-ink hover:bg-surface-2',
                  )
                }
              >
                <item.icon className="size-5 text-ink-muted" aria-hidden />
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </SlideOver>
    </>
  );
}
