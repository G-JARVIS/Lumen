import { Wordmark } from '../components/layout/Wordmark';

/** Shown while the session is being restored; no spinner, so a fast refresh doesn't flash one. */
export function BootSplash() {
  return (
    <div className="grid min-h-dvh place-items-center" role="status" aria-label="Loading Lumen">
      <Wordmark className="animate-fade-in opacity-70" />
    </div>
  );
}
