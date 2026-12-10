import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { Toaster } from 'sonner';

import { TooltipProvider } from '../components/ui/overlays';
import { useTheme } from '../design/useTheme';
import { refreshSession } from '../lib/api/client';
import { session } from '../lib/api/session';
import { createQueryClient } from '../lib/queries/queryClient';
import { ImportWatcher } from '../shell/ImportWatcher';

/**
 * Drop every cached query when the session ends or a different user signs in, so one user's
 * data can never render for another in the same tab (client-side half of tenant isolation).
 */
export function bindCacheToSession(qc: QueryClient): () => void {
  let previousUser = session.get().user?.id ?? null;
  return session.subscribe(() => {
    const { status, user } = session.get();
    const currentUser = user?.id ?? null;
    if (status === 'anonymous' || (previousUser && currentUser && previousUser !== currentUser)) {
      qc.clear();
    }
    previousUser = currentUser;
  });
}

export function AppProviders({ children, client }: { children: ReactNode; client?: QueryClient }) {
  const [qc] = useState(() => client ?? createQueryClient());
  const theme = useTheme();

  useEffect(() => bindCacheToSession(qc), [qc]);
  useEffect(() => {
    // Restore the session from the httpOnly refresh cookie. Single-flight: StrictMode's double
    // effect and any early 401s share one refresh request.
    if (session.get().status === 'unknown') void refreshSession();
  }, []);

  return (
    <QueryClientProvider client={qc}>
      {/* The motion library is not loaded here: components that need springs (review stack,
          drawers) wrap themselves in <MotionProvider>, so the shell stays light. */}
      <TooltipProvider delayDuration={300}>
        {children}
        <ImportWatcher />
        <Toaster
          theme={theme}
          position="bottom-right"
          mobileOffset={{ bottom: 88 }}
          toastOptions={{
            classNames: {
              toast:
                '!rounded-md !border !border-hairline !bg-surface !text-ink !shadow-overlay !font-sans',
              description: '!text-ink-muted',
              actionButton: '!bg-accent !text-on-accent',
            },
          }}
        />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
