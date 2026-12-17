import { FileText, MessageCircle, ArrowDownRight } from "lucide-react";

export default function ProductVisual() {
  return (
    <figure className="relative m-0 min-w-0 pb-2 pr-2 sm:pr-4" aria-label="Example answer with a source citation">
      <div className="paper-preview relative rounded-[1.25rem] border-2 border-foreground bg-surface p-4 sm:p-7">
        <div className="flex items-center gap-3 border-b border-dashed border-border-subtle pb-4">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-foreground bg-surface-2">
            <FileText size={20} aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="text-xs font-medium text-muted">Example source</p>
            <p className="break-words text-sm font-semibold">Fieldwork Handbook.pdf</p>
          </div>
        </div>
        <div className="mt-5 flex justify-end">
          <p className="max-w-[90%] rounded-xl rounded-br-sm bg-accent px-4 py-2.5 font-display text-lg text-accent-foreground">
            What should I bring to an interview?
          </p>
        </div>
        <div className="mt-4 flex items-start gap-2.5 sm:gap-3">
          <MessageCircle size={21} className="mt-1 shrink-0" aria-hidden="true" />
          <div className="min-w-0 rounded-xl rounded-tl-sm border border-foreground px-3 py-3 sm:px-4">
            <p className="text-sm leading-relaxed">Bring your interview guide, a consent form, and a notebook. Ask for permission before recording.</p>
            <span className="mt-3 inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-surface-2 px-2 py-1 font-mono text-xs">
              <FileText size={13} aria-hidden="true" /> Handbook · p. 8
            </span>
          </div>
        </div>
      </div>
      <figcaption className="mt-5 flex items-center justify-end gap-2 font-display text-lg text-muted sm:text-xl">
        <ArrowDownRight size={20} aria-hidden="true" /> Back to the exact page
      </figcaption>
    </figure>
  );
}
