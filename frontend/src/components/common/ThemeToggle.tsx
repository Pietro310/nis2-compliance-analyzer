import { useTheme } from "../../hooks/useTheme";
import { Icon } from "./Icon";

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const dark = theme === "dark";
  return (
    <button type="button" className="theme-toggle" onClick={toggle} aria-pressed={dark}
      title={dark ? "Passa al tema chiaro" : "Passa al tema scuro"}>
      <Icon name={dark ? "sun" : "moon"} size={16} />
      <span>{dark ? "Tema chiaro" : "Tema scuro"}</span>
    </button>
  );
}
