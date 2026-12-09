import { formatDistanceToNowStrict } from 'date-fns';
import { Bell } from 'lucide-react';

import { ErrorState } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { PopoverContent, PopoverRoot, PopoverTrigger } from '../components/ui/overlays';
import { cn } from '../lib/cn';
import { useMarkNotificationRead, useNotifications } from '../lib/queries';

export function NotificationsPopover() {
  const notifications = useNotifications();
  const markRead = useMarkNotificationRead();
  const items = notifications.data ?? [];
  const unread = items.filter((n) => !n.is_read).length;

  return (
    <PopoverRoot>
      <PopoverTrigger asChild>
        <Button
          variant="quiet"
          size="icon"
          className="relative"
          aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'}
        >
          <Bell />
          {unread > 0 ? (
            <span
              aria-hidden
              className="num absolute top-1.5 right-1.5 grid h-4 min-w-4 place-items-center rounded-full bg-accent px-1 text-[10px] leading-none font-semibold text-on-accent"
            >
              {unread > 9 ? '9+' : unread}
            </span>
          ) : null}
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label="Notifications" className="p-0">
        <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
          <h2 className="text-body font-medium">Notifications</h2>
          {unread > 0 ? <span className="text-caption text-ink-muted">{unread} unread</span> : null}
        </div>
        {notifications.isPending ? (
          <ul
            aria-busy="true"
            aria-label="Loading notifications"
            className="flex flex-col gap-3 p-4"
          >
            {[0, 1, 2].map((i) => (
              <li key={i} className="skeleton h-12 rounded-sm" />
            ))}
          </ul>
        ) : notifications.isError ? (
          <ErrorState
            className="m-3 border-0 p-3"
            title="Couldn't load notifications"
            error={notifications.error}
            onRetry={() => void notifications.refetch()}
          />
        ) : items.length === 0 ? (
          <p className="px-4 py-10 text-center text-body-sm text-ink-muted">
            You're all caught up.
          </p>
        ) : (
          <ul className="max-h-[400px] overflow-y-auto py-1">
            {items.map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  disabled={n.is_read}
                  onClick={() => markRead.mutate(n.id)}
                  className={cn(
                    'flex w-full gap-3 px-4 py-3 text-left hover:bg-surface-2 disabled:cursor-default',
                    n.is_read && 'hover:bg-transparent',
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      'mt-1.5 size-2 shrink-0 rounded-full',
                      n.is_read ? 'bg-transparent' : 'bg-accent-mark',
                    )}
                  />
                  <span className="min-w-0 flex-1">
                    <span
                      className={cn(
                        'block text-body-sm',
                        n.is_read ? 'text-ink-muted' : 'font-medium text-ink',
                      )}
                    >
                      {n.title}
                      {!n.is_read ? (
                        <span className="sr-only"> (unread — mark as read)</span>
                      ) : null}
                    </span>
                    <span className="mt-0.5 line-clamp-2 block text-caption text-ink-muted">
                      {n.body}
                    </span>
                    <span className="mt-1 block text-caption text-ink-muted">
                      {formatDistanceToNowStrict(new Date(n.created_at), { addSuffix: true })}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </PopoverRoot>
  );
}
