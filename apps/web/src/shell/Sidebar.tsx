import { PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { useState } from 'react';
import { NavLink } from 'react-router';

import { Wordmark } from '../components/layout/Wordmark';
import { Hint } from '../components/ui/overlays';
import { useSession } from '../lib/api/session';
import { cn } from '../lib/cn';
import { useIsDesktop } from '../lib/useMediaQuery';
import { navItemsFor } from './nav';

const STORAGE_KEY = 'lumen.sidebar';

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'collapsed';
  } catch {
    return false;
  }
}

/**
 * Left navigation (≥ 640px). Collapsible on desktop (choice persisted); always the icon rail
 * between 640 and 1023px. Width changes are instant — width is never animated.
 */
export function Sidebar() {
  const isDesktop = useIsDesktop();
  const { user } = useSession();
  const [userCollapsed, setUserCollapsed] = useState(readCollapsed);
  const collapsed = !isDesktop || userCollapsed;

  const toggle = () => {
    const next = !userCollapsed;
    setUserCollapsed(next);
    try {
      localStorage.setItem(STORAGE_KEY, next ? 'collapsed' : 'expanded');
    } catch {
      /* non-persistent is fine */
    }
  };

  return (
    <aside
      className={cn(
        'sticky top-0 hidden h-dvh flex-col border-r border-hairline bg-paper sm:flex',
        collapsed ? 'w-[72px]' : 'w-60',
      )}
      aria-label="Primary"
    >
      <div className={cn('flex h-16 items-center', collapsed ? 'justify-center' : 'px-6')}>
        <NavLink to="/" aria-label="Lumen — dashboard" className="rounded-xs">
          <Wordmark compact={collapsed} />
        </NavLink>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-2">
        <ul className="flex flex-col gap-0.5">
          {navItemsFor(user).map((item) => {
            const link = (
              <NavLink
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  cn(
                    'relative flex h-10 items-center gap-3 rounded-sm text-body-sm font-medium text-ink-muted hover:bg-surface-2 hover:text-ink',
                    collapsed ? 'justify-center' : 'px-3',
                    isActive &&
                      'bg-accent-soft text-accent-text hover:bg-accent-soft hover:text-accent-text before:absolute before:top-2 before:bottom-2 before:-left-3 before:w-0.5 before:rounded-full before:bg-accent',
                  )
                }
              >
                <item.icon className="size-[18px] shrink-0" aria-hidden />
                <span className={cn(collapsed && 'sr-only')}>{item.label}</span>
              </NavLink>
            );
            return (
              <li key={item.to}>
                {collapsed ? (
                  // Wrapped, not slotted: Radix's Slot merges className as strings, which would
                  // stringify NavLink's className function and drop the active styles.
                  <Hint content={item.label} side="right">
                    <span className="block">{link}</span>
                  </Hint>
                ) : (
                  link
                )}
              </li>
            );
          })}
        </ul>
      </nav>

      {isDesktop ? (
        <div className={cn('border-t border-hairline p-3', collapsed && 'flex justify-center')}>
          <button
            type="button"
            onClick={toggle}
            aria-expanded={!collapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className={cn(
              'flex h-9 items-center gap-3 rounded-sm text-body-sm text-ink-muted hover:bg-surface-2 hover:text-ink',
              collapsed ? 'w-10 justify-center' : 'w-full px-3',
            )}
          >
            {collapsed ? (
              <PanelLeftOpen className="size-[18px]" aria-hidden />
            ) : (
              <PanelLeftClose className="size-[18px]" aria-hidden />
            )}
            {!collapsed && <span>Collapse</span>}
          </button>
        </div>
      ) : null}
    </aside>
  );
}
