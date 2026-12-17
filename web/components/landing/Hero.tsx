import Link from "next/link";
import { ArrowDown, ArrowRight, FileText } from "lucide-react";
import ProductVisual from "./ProductVisual";
import { hero } from "@/lib/landing-content";

export default function Hero() {
  return (
    <section className="paper-hero relative isolate overflow-hidden px-4 pb-16 pt-28 sm:px-6 sm:pb-24 sm:pt-36">
      <div className="mx-auto grid max-w-6xl items-center gap-12 lg:grid-cols-[1fr_0.95fr] lg:gap-16">
        <div className="min-w-0">
          <p className="mb-5 inline-flex items-center gap-2 rounded-md border border-border-subtle bg-surface px-3 py-1.5 text-sm font-medium">
            <FileText size={16} aria-hidden="true" /> Ask your documents
          </p>
          <h1 className="text-balance font-display text-[clamp(3rem,7.5vw,6.5rem)] leading-[0.9] tracking-tight">
            Good questions.<br />
            <span className="paper-underline">Clear sources.</span>
          </h1>
          <p className="mt-7 max-w-lg text-pretty text-base leading-relaxed text-muted sm:text-lg">{hero.subtitle}</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/workspace" className="paper-button inline-flex items-center gap-2 rounded-lg border border-foreground bg-accent px-5 py-3 text-sm font-semibold text-accent-foreground">
              {hero.primaryCta} <ArrowRight size={17} aria-hidden="true" />
            </Link>
            <a href="#demo" className="paper-button inline-flex items-center gap-2 rounded-lg border border-foreground bg-surface px-5 py-3 text-sm font-semibold">
              {hero.secondaryCta} <ArrowDown size={17} aria-hidden="true" />
            </a>
          </div>
        </div>
        <ProductVisual />
      </div>
    </section>
  );
}
