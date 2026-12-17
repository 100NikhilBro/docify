import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import Reveal from "./Reveal";
import Logo from "./Logo";
import { brand, footer } from "@/lib/landing-content";

export default function Footer() {
  const year = new Date().getFullYear();

  return (
    <footer className="docify-footer relative isolate overflow-hidden border-t border-border-subtle px-4 pb-8 pt-12 sm:px-6 sm:pt-16">
      <Reveal distance={12} className="mx-auto max-w-6xl">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <Logo size={32} />
          <Link href="/workspace" className="inline-flex min-h-11 items-center gap-2 rounded border border-border-subtle bg-surface px-4 text-sm font-medium transition-colors hover:border-accent">
            Open workspace <ArrowUpRight size={15} aria-hidden="true" />
          </Link>
        </div>

        <Link href="/" aria-label="Docify home" className="docify-footer-wordmark block w-fit">
          {brand.name}
        </Link>

        <div className="grid grid-cols-2 gap-x-4 gap-y-8 border-t border-border-subtle pt-7 sm:grid-cols-[1fr_auto_auto] sm:gap-x-14">
          <p className="col-span-2 self-end font-mono text-xs text-muted sm:col-span-1 sm:row-start-1">
            © {year} {brand.name}
          </p>
          {footer.columns.map((column) => (
            <nav key={column.title} aria-label={column.title}>
              <p className="font-mono text-xs uppercase tracking-widest text-muted">{column.title}</p>
              <ul className="mt-3 space-y-2">
                {column.links.map((link) => (
                  <li key={link.label}>
                    <a href={link.href} className="text-sm text-foreground/80 underline-offset-4 transition-colors hover:text-foreground hover:underline">
                      {link.label}
                    </a>
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>
      </Reveal>
    </footer>
  );
}
