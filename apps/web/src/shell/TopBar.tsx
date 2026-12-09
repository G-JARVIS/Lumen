import { Moon, Plus, Search, Sun } from 'lucide-react';

import { Wordmark } from '../components/layout/Wordmark';
import { Button } from '../components/ui/button';
import { Hint, Kbd } from '../components/ui/overlays';
import { toggleTheme, useTheme } from '../design/useTheme';
import { NotificationsPopover } from './NotificationsPopover';
import { useShell } from './ShellContext';
import { UserMenu } from './UserMenu';

export const isMac = () =>
  typeof navigator !== 'undefined' &&
  /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

export function TopBar() {
  const { openPalette, openAddTransaction } = useShell();
  const theme = useTheme();
  const mod = isMac() ? '⌘' : 'Ctrl';

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b border-hairline bg-paper px-4 sm:gap-3 sm:px-6">
      <Wordmark className="sm:hidden" />

      {/* Search / palette trigger: a wide field on tablet+, an icon on phones. */}
      <button
        type="button"
        onClick={openPalette}
        aria-keyshortcuts="Control+K Meta+K"
        className="hidden h-10 w-full max-w-md items-center gap-3 rounded-sm border border-hairline bg-surface px-3 text-left text-body-sm text-ink-muted hover:border-border-strong sm:flex"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="flex-1 truncate">Search or jump to…</span>
        <span className="flex items-center gap-1" aria-hidden>
          <Kbd>{mod}</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>

      <div className="ml-auto flex items-center gap-1 sm:gap-2">
        <Button
          variant="quiet"
          size="icon"
          className="sm:hidden"
          onClick={openPalette}
          aria-label="Search or jump to"
        >
          <Search />
        </Button>
        <Button variant="primary" className="hidden sm:inline-flex" onClick={openAddTransaction}>
          <Plus aria-hidden />
          Add transaction
        </Button>
        <Hint content={theme === 'dark' ? 'Light theme' : 'Dark theme'}>
          <Button
            variant="quiet"
            size="icon"
            className="hidden sm:inline-flex"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          >
            {theme === 'dark' ? <Sun /> : <Moon />}
          </Button>
        </Hint>
        <NotificationsPopover />
        <UserMenu />
      </div>
    </header>
  );
}
