import type { ReactNode } from 'react';

/**
 * 180ms enter crossfade keyed on the route (CSS `animate-fade-in`, opacity only, so the shell does
 * not ship an animation library). There is deliberately no exit animation: the next page never
 * waits for the previous one to leave (rule §6.6). Reduced motion keeps the short fade only.
 */
export function RouteTransition({ routeKey, children }: { routeKey: string; children: ReactNode }) {
  return (
    <div key={routeKey} className="animate-fade-in">
      {children}
    </div>
  );
}
