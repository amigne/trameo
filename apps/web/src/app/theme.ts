export type Theme = "system" | "light" | "dark";

const KEY = "trameo.theme";
const ORDER: readonly Theme[] = ["system", "light", "dark"];

export function nextTheme(current: Theme): Theme {
  return ORDER[(ORDER.indexOf(current) + 1) % ORDER.length] ?? "system";
}

/** Changes of theme in a row, each less than three seconds after the one before. */
export interface ThemeStreak {
  count: number;
  at: number;
}

export function themeStreak(previous: ThemeStreak, now: number): ThemeStreak {
  return { count: now - previous.at < 3_000 ? previous.count + 1 : 1, at: now };
}

export function readTheme(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // storage unavailable (private browsing): the theme stays in memory
  }
}
