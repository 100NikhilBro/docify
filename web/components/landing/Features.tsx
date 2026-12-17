import { Check } from "lucide-react";
import SectionHeading from "./SectionHeading";
import Reveal from "./Reveal";
import FeatureVisual from "./FeatureVisual";
import { features } from "@/lib/landing-content";

const featureWidths = {
  answer: "lg:col-span-7",
  search: "lg:col-span-5",
  formats: "lg:col-span-5",
  privacy: "lg:col-span-7",
} satisfies Record<(typeof features)[number]["visual"], string>;

export default function Features() {
  return (
    <section id="features" className="px-4 py-20 sm:px-6 sm:py-28">
      <div className="mx-auto max-w-6xl">
        <SectionHeading title="Built so you can trust the answer" />

        <div className="mt-10 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-12">
          {features.map((feature, index) => (
            <Reveal key={feature.id} className={`min-w-0 ${featureWidths[feature.visual]}`} distance={16} delay={(index % 2) * 0.09}>
              <article className="grid h-full min-w-0 grid-rows-[1fr_auto] gap-6 rounded-lg border border-border-subtle bg-surface p-4 sm:p-6">
                <div>
                  <p className="font-mono text-xs uppercase tracking-wider text-muted">{feature.eyebrow}</p>
                  <h3 className="mt-3 text-2xl tracking-tight sm:text-3xl">{feature.title}</h3>
                  <p className="mt-3 text-sm leading-relaxed text-muted sm:text-base">{feature.description}</p>
                  <ul className="mt-5 space-y-2">
                    {feature.bullets.map((bullet) => (
                      <li key={bullet} className="flex items-start gap-2 text-sm leading-relaxed">
                        <Check size={15} className="mt-0.5 shrink-0 text-muted" aria-hidden="true" />
                        {bullet}
                      </li>
                    ))}
                  </ul>
                </div>
                <FeatureVisual visual={feature.visual} />
              </article>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
