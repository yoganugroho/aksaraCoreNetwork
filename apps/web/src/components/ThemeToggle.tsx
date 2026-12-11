'use client';

import { useState, useSyncExternalStore } from 'react';
import { useTranslations } from 'next-intl';
import { ComputerDesktopIcon, MoonIcon, SunIcon } from '@heroicons/react/24/outline';

type Theme = 'light' | 'dark' | 'system';

const ORDER: Theme[] = ['light', 'dark', 'system'];
// The labels are theme.<name> in messages/en.json
const ICONS: Record<Theme, typeof SunIcon> = { light: SunIcon, dark: MoonIcon, system: ComputerDesktopIcon };

// Same source the inline script in app/layout.tsx reads before first paint.
function readTheme(): Theme {
  if (typeof document === 'undefined') return 'system';
  const t = document.documentElement.getAttribute('data-theme');
  return t === 'light' || t === 'dark' ? t : 'system';
}

// The server can't know the saved theme, so the server render and the first
// client render both show 'system'; useSyncExternalStore then switches to the
// real one without a hydration mismatch (the landing page is server-rendered).
const noSubscribe = () => () => {};

export default function ThemeToggle() {
  const t = useTranslations('theme');
  const initial = useSyncExternalStore(noSubscribe, readTheme, () => 'system' as Theme);
  const [chosen, setTheme] = useState<Theme | null>(null);
  const theme = chosen ?? initial;

  const cycle = () => {
    const next = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];
    const root = document.documentElement;
    if (next === 'system') root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', next);
    try {
      if (next === 'system') localStorage.removeItem('theme');
      else localStorage.setItem('theme', next);
    } catch {
      // Storage blocked: the choice still applies for this page view.
    }
    setTheme(next);
  };

  const Icon = ICONS[theme];
  const label = t(theme);
  const nextLabel = t(ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length]);

  return (
    <button
      type="button"
      onClick={cycle}
      aria-label={t('switch', { theme: label, next: nextLabel })}
      title={t('label', { theme: label })}
      className="btn-ghost p-2"
    >
      <Icon className="h-5 w-5" aria-hidden />
    </button>
  );
}
