import { LogOut, Moon, Settings, Sun } from 'lucide-react';
import { useNavigate } from 'react-router';

import {
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from '../components/ui/overlays';
import { setTheme, type Theme } from '../design/theme';
import { useTheme } from '../design/useTheme';
import { logout } from '../lib/api/client';
import { useSession } from '../lib/api/session';

export function initials(name: string | null | undefined, email: string | undefined): string {
  const source = name?.trim() || email?.split('@')[0] || '?';
  const parts = source.split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : source.slice(0, 2);
  return letters.toUpperCase();
}

export function UserMenu() {
  const { user } = useSession();
  const theme = useTheme();
  const navigate = useNavigate();

  return (
    <MenuRoot>
      {/* The accessible name starts with the visible initials (WCAG 2.5.3, label in name). */}
      <MenuTrigger
        aria-label={`${initials(user?.full_name, user?.email)}: account menu for ${user?.full_name || user?.email || 'you'}`}
        className="grid size-9 place-items-center rounded-full border border-hairline bg-surface-2 text-caption font-semibold text-ink"
      >
        {initials(user?.full_name, user?.email)}
      </MenuTrigger>
      <MenuContent>
        <MenuLabel className="px-2.5 py-2">
          <span className="block truncate text-body-sm font-medium">
            {user?.full_name || 'Your account'}
          </span>
          <span className="block truncate text-caption text-ink-muted">{user?.email}</span>
        </MenuLabel>
        <MenuSeparator />
        <MenuItem onSelect={() => navigate('/settings')}>
          <Settings aria-hidden />
          Settings
        </MenuItem>
        <MenuSeparator />
        <MenuLabel className="px-2.5 pt-1 pb-1 text-caption text-ink-muted">Theme</MenuLabel>
        <MenuRadioGroup value={theme} onValueChange={(v) => setTheme(v as Theme)}>
          <MenuRadioItem value="light">
            <Sun aria-hidden />
            Light
          </MenuRadioItem>
          <MenuRadioItem value="dark">
            <Moon aria-hidden />
            Dark
          </MenuRadioItem>
        </MenuRadioGroup>
        <MenuSeparator />
        <MenuItem onSelect={() => void logout()}>
          <LogOut aria-hidden />
          Sign out
        </MenuItem>
      </MenuContent>
    </MenuRoot>
  );
}
