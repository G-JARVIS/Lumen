import { useEffect, useState } from 'react';

import { Wordmark } from '../components/layout/Wordmark';
import { Button } from '../components/ui/button';
import { refreshSession } from '../lib/api/client';

const AUTO_RETRY_MS = 15_000;

/**
 * The session could not be checked (rate limit, server or network). The user is probably still
 * signed in, so retry — automatically every 15s, or now — instead of showing the login page.
 */
export function SessionUnavailable() {
  const [retrying, setRetrying] = useState(false);
  const retry = async () => {
    setRetrying(true);
    await refreshSession();
    setRetrying(false);
  };

  useEffect(() => {
    const t = window.setInterval(() => void refreshSession(), AUTO_RETRY_MS);
    return () => window.clearInterval(t);
  }, []);

  return (
    <main id="main" className="grid min-h-dvh place-items-center px-6">
      <div className="flex max-w-sm flex-col items-center gap-4 text-center" role="alert">
        <Wordmark />
        <h1 className="font-display text-h2">We couldn't reach Lumen just now</h1>
        <p className="text-body-sm text-ink-muted">
          You're likely still signed in. We'll try again in a few seconds, or you can retry now.
        </p>
        <Button variant="primary" onClick={() => void retry()} loading={retrying}>
          Try again
        </Button>
      </div>
    </main>
  );
}
