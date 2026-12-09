/**
 * In-memory session. The access token never touches storage; the refresh token is an httpOnly
 * cookie the browser sends to /api/v1/auth/* only. A reload restores the session via refresh.
 */
import { useSyncExternalStore } from 'react';

import type { components } from './schema';

export type SessionUser = components['schemas']['UserResponse'];
/**
 * unknown: restoring on boot · authenticated · anonymous: no valid session (refresh said 401/403)
 * unavailable: the session could not be checked (rate-limited, server or network down). Not a
 * logout: the refresh cookie may be perfectly valid, so the UI offers a retry instead.
 */
export type SessionStatus = 'unknown' | 'authenticated' | 'anonymous' | 'unavailable';

export interface SessionState {
  status: SessionStatus;
  accessToken: string | null;
  user: SessionUser | null;
}

let state: SessionState = { status: 'unknown', accessToken: null, user: null };
const listeners = new Set<() => void>();

function emit(next: SessionState): void {
  state = next;
  listeners.forEach((l) => l());
}

export const session = {
  get: (): SessionState => state,
  token: (): string | null => state.accessToken,
  signIn(accessToken: string, user: SessionUser): void {
    emit({ status: 'authenticated', accessToken, user });
  },
  signOut(): void {
    emit({ status: 'anonymous', accessToken: null, user: null });
  },
  markUnavailable(): void {
    emit({ status: 'unavailable', accessToken: null, user: null });
  },
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  /** Test helper: back to the initial "unknown" state. */
  reset(): void {
    emit({ status: 'unknown', accessToken: null, user: null });
  },
};

export function useSession(): SessionState {
  return useSyncExternalStore(session.subscribe, session.get, session.get);
}
