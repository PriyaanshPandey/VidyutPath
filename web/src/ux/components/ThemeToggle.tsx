import React from "react";
import { Moon, Sun } from "lucide-react";
import { useTheme } from "../ThemeContext";

export const ThemeToggle: React.FC<{ variant?: "segment" | "button"; className?: string }> = ({
  variant = "button",
  className = "",
}) => {
  const { isLight, toggleTheme } = useTheme();
  const label = isLight ? "Switch to dark theme" : "Switch to light theme";

  if (variant === "segment") {
    return (
      <button
        type="button"
        onClick={toggleTheme}
        title={label}
        aria-label={label}
        className={`flex h-9 items-center justify-center gap-1.5 px-3 text-xs font-medium text-ivory hover:bg-charcoal whitespace-nowrap leading-none transition-colors ${className}`}
      >
        {isLight ? (
          <Moon className="h-3.5 w-3.5 shrink-0 text-gold-text" />
        ) : (
          <Sun className="h-3.5 w-3.5 shrink-0 text-gold-text" />
        )}
        <span className="hidden sm:inline">{isLight ? "Dark" : "Light"}</span>
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={toggleTheme}
      title={label}
      aria-label={label}
      className={`inline-flex h-8 items-center gap-1.5 rounded border border-ash bg-rail px-2.5 text-xs font-medium text-ivory hover:bg-charcoal transition-colors ${className}`}
    >
      {isLight ? (
        <Moon className="h-3.5 w-3.5 text-gold-text" />
      ) : (
        <Sun className="h-3.5 w-3.5 text-gold-text" />
      )}
      <span>{isLight ? "Dark" : "Light"}</span>
    </button>
  );
};
