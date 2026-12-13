import { Navigate, Outlet, useLocation, useSearchParams } from 'react-router';

import { ErrorState } from '../components/layout/states';
import { useSession } from '../lib/api/session';
import { useWallets } from '../lib/queries';
import { BootSplash } from './BootSplash';
import { SessionUnavailable } from './SessionUnavailable';

/** Only same-origin paths are accepted as a post-login destination (no open redirect). */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.includes('\\')) return '/';
  return raw;
}

export function RequireAuth() {
  const { status } = useSession();
  const location = useLocation();
  if (status === 'unknown') return <BootSplash />;
  if (status === 'unavailable') return <SessionUnavailable />;
  if (status === 'anonymous') {
    const next = `${location.pathname}${location.search}`;
    const qs = next === '/' ? '' : `?next=${encodeURIComponent(next)}`;
    return <Navigate to={`/login${qs}`} replace />;
  }
  return <Outlet />;
}

export function GuestOnly() {
  const { status } = useSession();
  const [params] = useSearchParams();
  if (status === 'unknown') return <BootSplash />;
  if (status === 'authenticated') return <Navigate to={safeNext(params.get('next'))} replace />;
  return <Outlet />;
}

/** A user with no wallets has nothing to record against: send them to set one up first. */
export function OnboardingGate() {
  const wallets = useWallets();
  if (wallets.isPending) return <BootSplash />;
  if (wallets.isError) {
    return (
      <div className="mx-auto max-w-lg px-6 py-24">
        <ErrorState
          title="We couldn't load your wallets"
          error={wallets.error}
          onRetry={() => void wallets.refetch()}
        />
      </div>
    );
  }
  // Archived wallets count: the Wallets page is where they are restored.
  if (wallets.data.length === 0) {
    return <Navigate to="/onboarding" replace />;
  }
  return <Outlet />;
}
