import { useCallback, useState } from "react";

export type Theme = "light" | "dark";

const current = (): Theme => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

/** Light/dark theme: applied on <html data-theme>, remembered in this browser (index.html applies it on load). */
export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(current);
  const setTheme = useCallback((t: Theme) => {
    document.documentElement.dataset.theme = t;
    try {
      localStorage.setItem("theme", t);
    } catch {
      /* private mode: the choice lasts for this page only */
    }
    setThemeState(t);
  }, []);
  return { theme, setTheme, toggle: () => setTheme(theme === "dark" ? "light" : "dark") };
}
