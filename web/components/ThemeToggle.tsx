"use client";

import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";

const themeKey = "docify-workspace-theme";
const themeEvent = "docify-theme-change";

function subscribeTheme(onChange: () => void) {
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  const syncStorage = (event: StorageEvent) => {
    if (event.key !== themeKey && event.key !== null) return;
    if (event.newValue === "dark" || event.newValue === "light") {
      document.documentElement.dataset.theme = event.newValue;
    } else {
      delete document.documentElement.dataset.theme;
    }
    onChange();
  };
  system.addEventListener("change", onChange);
  window.addEventListener("storage", syncStorage);
  window.addEventListener(themeEvent, onChange);
  return () => {
    system.removeEventListener("change", onChange);
    window.removeEventListener("storage", syncStorage);
    window.removeEventListener(themeEvent, onChange);
  };
}

function prefersDark() {
  const theme = document.documentElement.dataset.theme;
  return theme ? theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export default function ThemeToggle() {
  const dark = useSyncExternalStore(subscribeTheme, prefersDark, () => false);

  return (
    <Button
      type="button"
      variant="outline"
      size="icon-lg"
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      title={dark ? "Light mode" : "Dark mode"}
      className="rounded-sm border-border-subtle bg-surface text-muted hover:bg-surface-2 hover:text-foreground"
      onClick={() => {
        const next = dark ? "light" : "dark";
        document.documentElement.dataset.theme = next;
        try { localStorage.setItem(themeKey, next); } catch {}
        window.dispatchEvent(new Event(themeEvent));
      }}
    >
      {dark ? <Sun size={17} /> : <Moon size={17} />}
    </Button>
  );
}
