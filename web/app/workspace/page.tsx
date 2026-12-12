"use client";

import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";
import ChatInterface from "@/components/ChatInterface";
import Logo from "@/components/landing/Logo";
import Link from "next/link";
import { UserButton } from "@clerk/nextjs";
import { brand } from "@/lib/landing-content";

const themeKey = "docify-workspace-theme";
const themeEvent = "docify-theme-change";

function subscribeTheme(onChange: () => void) {
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
  systemTheme.addEventListener("change", onChange);
  window.addEventListener("storage", onChange);
  window.addEventListener(themeEvent, onChange);
  return () => {
    systemTheme.removeEventListener("change", onChange);
    window.removeEventListener("storage", onChange);
    window.removeEventListener(themeEvent, onChange);
  };
}

function prefersDark() {
  const saved = localStorage.getItem(themeKey);
  return saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export default function WorkspacePage() {
  const dark = useSyncExternalStore(subscribeTheme, prefersDark, () => false);

  return (
    <div data-theme={dark ? "dark" : "light"} className="flex h-dvh w-full flex-col bg-background font-sans text-foreground">
      <header className="relative flex h-14 flex-none items-center justify-between border-b border-border-subtle bg-surface px-4 sm:px-6">
        <Link
          href="/"
          className="group flex items-center gap-2.5 transition-opacity hover:opacity-90"
        >
          <Logo size={28} className="transition-transform group-hover:scale-105" />
          <div className="flex flex-col leading-tight">
            <span className="font-display text-[17px] font-semibold tracking-tight text-foreground">
              {brand.name}
            </span>
            <span className="hidden text-[10px] font-medium text-muted sm:block">
              {brand.tagline}
            </span>
          </div>
        </Link>
        <div className="flex items-center gap-3 sm:gap-4">
          <button
            type="button"
            aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
            title={dark ? "Light mode" : "Dark mode"}
            className="grid size-9 place-items-center rounded-lg border border-border-subtle text-muted hover:bg-surface-2 hover:text-foreground focus-visible:outline-accent"
            onClick={() => {
              localStorage.setItem(themeKey, dark ? "light" : "dark");
              window.dispatchEvent(new Event(themeEvent));
            }}
          >
            {dark ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          <UserButton
            appearance={{
              elements: { avatarBox: "h-8 w-8 ring-2 ring-border-subtle" },
            }}
          />
        </div>
      </header>
      <main className="relative flex-1 overflow-hidden">
        <ChatInterface />
      </main>
    </div>
  );
}
