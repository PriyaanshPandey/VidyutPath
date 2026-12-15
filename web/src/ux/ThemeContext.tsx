import React, { createContext, useContext, useEffect, useState } from "react";

export type UxTheme = "dark" | "light";

interface ThemeContextValue {
  theme: UxTheme;
  isLight: boolean;
  setTheme: (next: UxTheme) => void;
  toggleTheme: () => void;
}

const STORAGE_KEY = "vidyutpath_theme";

const ThemeContext = createContext<ThemeContextValue>({
  theme: "dark",
  isLight: false,
  setTheme: () => {},
  toggleTheme: () => {},
});

function readInitialTheme(): UxTheme {
  if (typeof window === "undefined") return "dark";
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage access issues
  }
  return "dark";
}

function applyRootTheme(theme: UxTheme): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.classList.remove("dark", "light");
  root.classList.add(theme);
  root.dataset.theme = theme;
}

export const ThemeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [theme, setThemeState] = useState<UxTheme>(readInitialTheme);

  useEffect(() => {
    applyRootTheme(theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Ignore storage write issues
    }
  }, [theme]);

  const setTheme = (next: UxTheme) => setThemeState(next);
  const toggleTheme = () => setThemeState((t) => (t === "dark" ? "light" : "dark"));

  return (
    <ThemeContext.Provider value={{ theme, isLight: theme === "light", setTheme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
};

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
