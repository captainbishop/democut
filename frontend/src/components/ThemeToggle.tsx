import { Moon, Sun } from "lucide-react";
import { setThemeWipeOrigin, type Theme } from "../lib/theme";
import IconSwap from "./motion/IconSwap";

interface ThemeToggleProps {
  theme: Theme;
  onToggle: () => void;
}

/** Switch the app theme, with the new one opening as a circle from `el`. */
export function toggleThemeFrom(el: Element | null, onToggle: () => void): void {
  if (el) {
    const rect = el.getBoundingClientRect();
    setThemeWipeOrigin(rect.left + rect.width / 2, rect.top + rect.height / 2);
  }
  onToggle();
}

export default function ThemeToggle({ theme, onToggle }: ThemeToggleProps) {
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      data-theme-toggle
      onClick={(event) => toggleThemeFrom(event.currentTarget, onToggle)}
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
      className="studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground"
    >
      <IconSwap
        shown={theme === "dark" ? "sun" : "moon"}
        icons={{
          sun: <Sun className="h-4 w-4" />,
          moon: <Moon className="h-4 w-4" />,
        }}
      />
    </button>
  );
}
