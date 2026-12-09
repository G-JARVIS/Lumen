import { useEffect, useState } from 'react';

import { getTheme, onThemeChange, setTheme, type Theme } from './theme';

export function useTheme(): Theme {
  const [theme, setThemeState] = useState<Theme>(getTheme);
  useEffect(() => onThemeChange(setThemeState), []);
  return theme;
}

export function toggleTheme(): void {
  setTheme(getTheme() === 'dark' ? 'light' : 'dark');
}
