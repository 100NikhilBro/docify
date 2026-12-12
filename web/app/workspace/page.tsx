"use client";

import ChatInterface from "@/components/ChatInterface";
import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import Logo from "@/components/landing/Logo";
import Link from "next/link";
import { UserButton } from "@clerk/nextjs";
import { brand } from "@/lib/landing-content";

const themeKey = "docify-chat-theme";
const themeEvent = "docify-chat-theme-change";
let sessionTheme: boolean | undefined;

function readDarkTheme() {
  try {
    return localStorage.getItem(themeKey) === "dark";
  } catch {
    return sessionTheme ?? false;
  }
}

function subscribeTheme(listener: () => void) {
  window.addEventListener("storage", listener);
  window.addEventListener(themeEvent, listener);
  return () => {
    window.removeEventListener("storage", listener);
    window.removeEventListener(themeEvent, listener);
  };
}

export default function WorkspacePage() {
  const dark = useSyncExternalStore(subscribeTheme, readDarkTheme, () => false);
  return (
    <div data-chat-theme={dark ? "dark" : "light"} className="flex h-dvh w-full flex-col bg-background font-sans text-foreground">
      <header className="relative flex h-14 flex-none items-center justify-between border-b border-border-subtle bg-surface/90 px-4 backdrop-blur-xl sm:px-6">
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
          <Button type="button" size="icon" variant="outline"
            aria-label={dark ? "Switch chat to light mode" : "Switch chat to dark mode"}
            title={dark ? "Switch chat to light mode" : "Switch chat to dark mode"}
            onClick={() => {
              sessionTheme = !dark;
              try { localStorage.setItem(themeKey, dark ? "light" : "dark"); } catch {}
              window.dispatchEvent(new Event(themeEvent));
            }}>
            {dark ? <Sun /> : <Moon />}
          </Button>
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
