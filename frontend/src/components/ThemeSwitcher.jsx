import React from 'react';
import { useTheme } from '../context/ThemeContext.jsx';
import AppIcon from './AppIcon.jsx';

export default function ThemeSwitcher() {
  const { preference, setPreference } = useTheme();
  const isDark = preference === 'dark';
  const nextTheme = isDark ? 'light' : 'dark';
  return (
    <button
      type="button"
      className="sqms-theme-control"
      aria-label={`${isDark ? 'Dark' : 'Light'} theme. Switch to ${nextTheme} theme`}
      aria-pressed={isDark}
      title={`Switch to ${nextTheme} theme`}
      onClick={() => setPreference(nextTheme)}
    >
      <AppIcon name={isDark ? 'moon' : 'sun'} size={17} />
    </button>
  );
}
