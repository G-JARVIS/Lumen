import { useEffect, useRef, useState, type ReactNode } from 'react';

import { cn } from '../../lib/cn';

// One deferred mount per idle period, so below-the-fold panels render as separate short tasks
// instead of one long one when the page settles.
const queue: Array<() => void> = [];
let scheduled = false;
const idle = (cb: () => void): void => {
  // Safari has no requestIdleCallback.
  if (typeof window.requestIdleCallback === 'function') {
    window.requestIdleCallback(cb, { timeout: 2000 });
  } else {
    setTimeout(cb, 200);
  }
};

function drain() {
  scheduled = false;
  queue.shift()?.();
  if (queue.length) schedule();
}
function schedule() {
  if (scheduled) return;
  scheduled = true;
  idle(drain);
}

/**
 * Mounts `children` (and so starts their queries) when the placeholder comes within 400px of the
 * viewport, or in the browser's next idle period, whichever is first. For below-the-fold dashboard
 * panels: they stay out of the first render, yet are in the DOM shortly after load for screen
 * readers and find-in-page without scrolling. Without IntersectionObserver it mounts at once.
 */
export function LazyMount({
  children,
  label,
  className,
}: {
  children: ReactNode;
  /** What is loading, for the placeholder's accessible busy state. */
  label: string;
  className?: string;
}) {
  const [ready, setReady] = useState(() => typeof IntersectionObserver === 'undefined');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (ready || !ref.current) return;
    let done = false;
    const mount = () => {
      if (done) return;
      done = true;
      setReady(true);
    };
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) mount();
      },
      { rootMargin: '400px 0px' },
    );
    io.observe(ref.current);
    queue.push(mount);
    schedule();
    return () => {
      done = true;
      io.disconnect();
      const i = queue.indexOf(mount);
      if (i >= 0) queue.splice(i, 1);
    };
  }, [ready]);

  if (ready) return <>{children}</>;
  return (
    <div
      ref={ref}
      role="status"
      aria-busy="true"
      aria-label={`Loading ${label}`}
      className={cn('min-h-[360px] flex-1 rounded-md border border-hairline bg-surface', className)}
    />
  );
}
