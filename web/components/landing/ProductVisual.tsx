import { ArrowUpRight, FileText } from "lucide-react";

export default function ProductVisual() {
  return (
    <figure className="hero-preview studio-panel relative m-0 min-w-0 overflow-hidden rounded-lg border border-border-subtle" aria-label="Example of a Docify answer and its source">
      <figcaption className="flex items-center justify-between gap-3 border-b border-border-subtle px-4 py-3 font-mono text-xs text-muted sm:px-6">
        <span className="flex min-w-0 items-center gap-2">
          <FileText size={15} className="shrink-0" aria-hidden="true" />
          <span className="truncate">Fieldwork Handbook.pdf</span>
        </span>
        <span className="shrink-0">Example</span>
      </figcaption>
      <div className="px-4 py-6 sm:px-6 sm:py-8">
        <p className="font-mono text-xs text-muted">Question</p>
        <p className="prompt-edge prompt-edge--active mt-2 rounded-md border px-3 py-3 text-lg tracking-tight sm:px-4 sm:text-xl">What should I bring to an interview?</p>
        <div className="mt-6 border-t border-border-subtle pt-5">
          <p className="font-mono text-xs text-muted">Answer</p>
          <p className="mt-2 max-w-md text-sm leading-relaxed sm:text-base">
            Bring your interview guide, a consent form, and a notebook. Ask for permission before recording.
          </p>
        </div>
        <blockquote className="mt-6 border-l-2 border-[var(--demo-violet)] bg-[var(--demo-violet-surface)] px-3 py-3 sm:px-4">
          <p className="text-sm leading-relaxed text-[#e2d8f5]">
            “Before recording an interview, ask the participant for permission.”
          </p>
          <cite className="mt-2 flex items-center gap-1 font-mono text-xs text-[var(--demo-violet)] not-italic">
            Handbook · p. 8 <ArrowUpRight size={13} aria-hidden="true" />
          </cite>
        </blockquote>
      </div>
    </figure>
  );
}
