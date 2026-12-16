"use client";

import { useCallback, useEffect, useState } from "react";

export type Theme = "dark" | "light";
const KEY = "partsdesk-theme";

function stored(): Theme {
  try {
    return localStorage.getItem(KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark"; // storage blocked: dark is the default look
  }
}

/** Dark by default; the choice is remembered in this browser only. */
export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setThemeState] = useState<Theme>("dark");

  useEffect(() => {
    const t = stored();
    setThemeState(t);
    document.documentElement.dataset.theme = t;
  }, []);

  const setTheme = useCallback((t: Theme) => {
    setThemeState(t);
    document.documentElement.dataset.theme = t;
    try {
      localStorage.setItem(KEY, t);
    } catch {
      // not remembered; still applied for this visit
    }
  }, []);

  return [theme, setTheme];
}

/** Applies the remembered theme on pages without the app frame (login, register...). */
export function ThemeSync() {
  useTheme();
  return null;
}
