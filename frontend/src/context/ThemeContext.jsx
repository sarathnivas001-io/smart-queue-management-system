import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';

const ThemeContext = createContext(null);
const STORAGE_KEY = 'sqms-theme';

function readPreference() {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return ['light', 'dark'].includes(value) ? value : 'light';
  } catch {
    return 'light';
  }
}

export function ThemeProvider({ children }) {
  const [preference, setPreference] = useState(readPreference);

  useEffect(() => {
    document.documentElement.dataset.theme = preference;
    document.documentElement.classList.toggle('dark', preference === 'dark');
    document.documentElement.style.colorScheme = preference;
  }, [preference]);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, preference);
    } catch {
      // Theme preference remains available for the current session.
    }
  }, [preference]);

  const value = useMemo(() => ({ preference, setPreference }), [preference]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error('useTheme must be used within ThemeProvider');
  return value;
}
