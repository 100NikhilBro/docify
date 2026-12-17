import Link from "next/link";
import { ArrowDown, ArrowRight } from "lucide-react";
import ProductVisual from "./ProductVisual";
import { hero } from "@/lib/landing-content";

export default function Hero() {
  return (
    <section className="studio-hero relative isolate overflow-hidden border-b border-border-subtle px-4 pb-16 pt-28 sm:px-6 sm:pb-24 sm:pt-36">
      <div className="mx-auto max-w-5xl">
        <div className="hero-intro mx-auto max-w-3xl text-center">
          <h1 className="text-balance font-display text-[clamp(2.6rem,5vw,4.25rem)] font-normal leading-[1.04] tracking-[-0.055em]">
            Answers from your documents.
          </h1>
          <p className="hero-description mx-auto mt-5 max-w-lg text-pretty text-base leading-relaxed text-muted sm:text-lg">{hero.subtitle}</p>
          <div className="hero-actions mt-7 flex flex-wrap justify-center gap-3">
            <Link href="/workspace" className="studio-button inline-flex items-center gap-2 rounded-[4px] border border-transparent bg-foreground px-5 py-3 text-sm font-semibold text-background">
              {hero.primaryCta} <ArrowRight size={17} aria-hidden="true" />
            </Link>
            <a href="#demo" className="studio-button inline-flex items-center gap-2 rounded-[4px] border border-border-subtle bg-surface px-5 py-3 text-sm font-semibold">
              {hero.secondaryCta} <ArrowDown size={17} aria-hidden="true" />
            </a>
          </div>
        </div>
        <div className="mx-auto mt-10 max-w-2xl sm:mt-14">
          <ProductVisual />
        </div>
      </div>
    </section>
  );
}
