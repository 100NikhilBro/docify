import Link from "next/link";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import CitationDemo from "./CitationDemo";

export default function Hero() {
  return (
    <section className="hero-field">
      <div className="mx-auto grid max-w-[1440px] gap-9 px-4 pb-10 pt-12 sm:px-8 sm:pb-14 sm:pt-16 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.15fr)] lg:items-center lg:gap-10 lg:px-10 lg:py-24 xl:gap-16">
        <div className="min-w-0">
          <h1 className="hero-title font-display">
            Find the line<br />that <em>matters.</em>
          </h1>
          <p className="mt-6 max-w-[35ch] text-base leading-relaxed text-muted sm:text-lg">
            Ask questions across your documents and video transcripts. Open the page or timestamp behind the answer.
          </p>
          <div className="mt-7 flex flex-wrap items-center gap-2.5 sm:mt-9">
            <Button asChild size="lg" className="h-12 rounded-sm px-4 font-semibold">
              <Link href="/workspace">Open workspace <ArrowUpRight aria-hidden="true" /></Link>
            </Button>
            <Button asChild size="lg" variant="outline" className="h-12 rounded-sm border-border-subtle bg-transparent px-4">
              <a href="#demo">Try an example <ArrowDownRight aria-hidden="true" /></a>
            </Button>
          </div>
        </div>
        <CitationDemo />
      </div>
    </section>
  );
}
