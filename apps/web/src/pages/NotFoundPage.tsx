import { Link } from 'react-router';

import { Button } from '../components/ui/button';

export default function NotFoundPage() {
  return (
    <main id="main" className="grid min-h-[60dvh] place-items-center px-6 text-center">
      <div>
        <p className="num font-display text-display text-ink-muted">404</p>
        <h1 className="mt-2 font-display text-h2">There's nothing at this address</h1>
        <Button asChild variant="primary" className="mt-6">
          <Link to="/">Back to the dashboard</Link>
        </Button>
      </div>
    </main>
  );
}
