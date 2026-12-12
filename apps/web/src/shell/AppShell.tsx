import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { Outlet, useLocation } from 'react-router';

import { FeedbackProvider } from '../components/ai/FeedbackProvider';
import { useSession } from '../lib/api/session';
import { RouteTransition } from '../motion/RouteTransition';
import { BottomTabs } from './BottomTabs';
import { ShellContext, type ShellActions } from './ShellContext';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';

// The palette (cmdk) and the add form (react-hook-form + zod) load on first use, keeping them
// out of the shell's initial chunk. Once mounted they stay mounted, so reopening is instant.
const CommandPalette = lazy(() =>
  import('./CommandPalette').then((m) => ({ default: m.CommandPalette })),
);
const AddTransactionSheet = lazy(() =>
  import('./AddTransactionSheet').then((m) => ({ default: m.AddTransactionSheet })),
);

/** Shown on every page of the shared demo account, so nobody mistakes its data for real money. */
function DemoBanner() {
  const { user } = useSession();
  if (!user?.is_demo) return null;
  return (
    <p
      role="note"
      className="border-b border-hairline bg-info-soft px-4 py-2 text-center text-body-sm text-info"
    >
      Demo account. Transactions are simulated or replayed from held-out public datasets, not real
      money.
    </p>
  );
}

export function AppShell() {
  const location = useLocation();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [paletteLoaded, setPaletteLoaded] = useState(false);
  const [addLoaded, setAddLoaded] = useState(false);
  if (paletteOpen && !paletteLoaded) setPaletteLoaded(true);
  if (addOpen && !addLoaded) setAddLoaded(true);

  const openPalette = useCallback(() => setPaletteOpen(true), []);
  const openAddTransaction = useCallback(() => setAddOpen(true), []);
  const actions = useMemo<ShellActions>(
    () => ({ openPalette, openAddTransaction }),
    [openPalette, openAddTransaction],
  );

  // Ctrl/Cmd + K toggles the palette from anywhere, including inside inputs.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) {
        e.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <ShellContext.Provider value={actions}>
      <FeedbackProvider>
        <a
          href="#main"
          className="sr-only z-50 rounded-sm bg-accent px-4 py-2 text-on-accent focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
        >
          Skip to content
        </a>
        <div className="min-h-dvh sm:grid sm:grid-cols-[auto_minmax(0,1fr)]">
          <Sidebar />
          <div className="flex min-w-0 flex-col">
            <DemoBanner />
            <TopBar />
            <main
              id="main"
              tabIndex={-1}
              className="mx-auto w-full max-w-[1280px] flex-1 px-4 pt-6 pb-28 outline-none sm:px-6 sm:pt-8 sm:pb-16"
            >
              <RouteTransition routeKey={location.pathname}>
                <Outlet />
              </RouteTransition>
            </main>
          </div>
        </div>
        <BottomTabs />
        <Suspense fallback={null}>
          {paletteLoaded ? (
            <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
          ) : null}
          {addLoaded ? <AddTransactionSheet open={addOpen} onOpenChange={setAddOpen} /> : null}
        </Suspense>
      </FeedbackProvider>
    </ShellContext.Provider>
  );
}
