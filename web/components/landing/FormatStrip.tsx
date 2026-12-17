import Reveal from "./Reveal";
import { formats } from "@/lib/landing-content";

export default function FormatStrip() {
  return (
    <section aria-label="Supported source formats" className="border-b border-border-subtle bg-surface px-4 py-5 sm:px-6">
      <Reveal distance={10}>
        <ul className="mx-auto flex max-w-6xl flex-wrap items-center justify-center gap-2.5 sm:gap-4">
          {formats.map(({ ext, icon: Icon, label }) => (
            <li key={ext} title={label} className="format-chip inline-flex items-center gap-2 rounded-lg border border-border-subtle bg-paper px-3 py-2">
              <Icon size={16} aria-hidden="true" />
              <span className="text-sm font-semibold">{ext === "YOUTUBE" ? "YouTube" : ext}</span>
            </li>
          ))}
        </ul>
      </Reveal>
    </section>
  );
}
