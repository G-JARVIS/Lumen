import { useRef, type ReactNode } from 'react';

/**
 * 180ms enter crossfade keyed on the route (CSS `animate-fade-in`, opacity only, so the shell does
 * not ship an animation library). There is deliberately no exit animation: the next page never
 * waits for the previous one to leave (rule §6.6). Reduced motion keeps the short fade only.
 *
 * The first route after load is not faded: it would start the page at opacity 0, which delays the
 * first meaningful paint (and LCP) behind whatever the main thread is doing. Only navigations fade.
 */
export function RouteTransition({ routeKey, children }: { routeKey: string; children: ReactNode }) {
  const initialKey = useRef(routeKey);
  const navigated = useRef(false);
  // Idempotent per render: once the key has moved off the first route, every later route fades.
  if (routeKey !== initialKey.current) navigated.current = true;
  return (
    <div key={routeKey} className={navigated.current ? 'animate-fade-in' : undefined}>
      {children}
    </div>
  );
}
