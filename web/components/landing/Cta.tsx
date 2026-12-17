"use client";

import React from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import Reveal from "./Reveal";
import { finalCta } from "@/lib/landing-content";

export default function Cta() {
  return (
    <section className="px-4 py-20 sm:px-6 sm:py-28">
      <Reveal className="mx-auto max-w-5xl">
        <div className="studio-panel relative rounded-xl border border-border-subtle bg-surface px-6 py-12 text-center sm:px-12 sm:py-16">
          <div className="relative">
            <h2 className="mx-auto max-w-2xl text-balance font-display text-4xl tracking-tight sm:text-6xl">
              {finalCta.title}
            </h2>
            <p className="mx-auto mt-5 max-w-xl text-pretty text-base leading-relaxed text-muted sm:text-lg">
              {finalCta.subtitle}
            </p>
            <div className="mt-9 flex justify-center">
              <Link
                href="/workspace"
                className="studio-button group inline-flex items-center justify-center gap-2 rounded-[4px] border border-transparent bg-foreground px-6 py-3 text-sm font-semibold text-background"
              >
                {finalCta.primary}
                <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
              </Link>
            </div>
          </div>
        </div>
      </Reveal>
    </section>
  );
}
