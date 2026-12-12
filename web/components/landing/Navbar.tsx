"use client";

import { SignInButton, UserButton, useUser } from "@clerk/nextjs";
import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import ThemeToggle from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import Logo from "./Logo";

export default function Navbar() {
  const { isSignedIn } = useUser();

  return (
    <header className="border-b border-border-subtle bg-background">
      <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-3 px-4 sm:h-[4.5rem] sm:px-8 lg:px-10">
        <Link href="/" className="flex shrink-0 items-center gap-2" aria-label="Docify home">
          <Logo size={31} />
          <span className="font-display text-[1.65rem] font-semibold tracking-tight">Docify</span>
        </Link>
        <nav aria-label="Main navigation" className="hidden items-center gap-7 text-sm font-medium text-muted md:flex">
          <a className="hover:text-foreground" href="#how-it-works">How it works</a>
          <a className="hover:text-foreground" href="#demo">Demo</a>
          <a className="hover:text-foreground" href="#faq">FAQ</a>
        </nav>
        <div className="flex items-center gap-2 sm:gap-3">
          <ThemeToggle />
          {isSignedIn ? (
            <UserButton />
          ) : (
            <SignInButton mode="modal">
              <Button variant="ghost" className="h-10 rounded-sm px-2.5 sm:px-4">Sign in</Button>
            </SignInButton>
          )}
          <Button asChild size="icon" className="hidden h-10 w-auto rounded-sm px-3 sm:inline-flex">
            <Link href="/workspace">Workspace <ArrowUpRight aria-hidden="true" /></Link>
          </Button>
        </div>
      </div>
    </header>
  );
}
