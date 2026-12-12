"use client";

import { useState } from "react";
import { ArrowDownRight, FileText, PanelsTopLeft, Presentation, Video } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PointerHighlight } from "@/components/ui/pointer-highlight";

const examples = [
  {
    name: "PDF",
    icon: FileText,
    filename: "Fieldwork handbook.pdf",
    question: "When do applications close?",
    answer: "Apply by Friday, 14 May. If you need an extension, write to the coordinator before the deadline.",
    references: [
      { label: "p. 08", heading: "Application deadline", excerpt: "Applications must be submitted by Friday, 14 May." },
      { label: "p. 11", heading: "Extension requests", excerpt: "Requests for extensions must be made to the coordinator before the deadline." },
    ],
  },
  {
    name: "Slides",
    icon: Presentation,
    filename: "Research kickoff.pptx",
    question: "What should the team deliver first?",
    answer: "Start with a one-page research plan. The interview guide comes after the plan is approved.",
    references: [
      { label: "Slide 03", heading: "First deliverable", excerpt: "Draft a one-page research plan covering scope, audience, and open questions." },
      { label: "Slide 05", heading: "Interview prep", excerpt: "Prepare the interview guide once the research plan has been approved." },
    ],
  },
  {
    name: "YouTube",
    icon: Video,
    filename: "Studio tour transcript",
    question: "Why did they prototype in cardboard?",
    answer: "Cardboard made it easy to change the dimensions before committing to a wooden build.",
    references: [
      { label: "02:18", heading: "The first prototype", excerpt: "We tried it in cardboard first because we could cut it down or build it up in minutes." },
      { label: "03:42", heading: "Final materials", excerpt: "Once the dimensions felt right, we moved to wood." },
    ],
  },
];

function Example({ example }: { example: (typeof examples)[number] }) {
  const [selected, setSelected] = useState(0);
  const reference = example.references[selected];

  return (
    <div className="grid min-w-0 gap-3 p-3 sm:grid-cols-[1.08fr_0.92fr] sm:p-4">
      <div className="min-w-0 px-1 pb-1 pt-2 sm:px-2">
        <p className="text-sm font-semibold leading-snug sm:text-base">{example.question}</p>
        <p className="mt-3 text-sm leading-relaxed text-muted">{example.answer}</p>
        <div className="mt-4 flex flex-wrap gap-1.5" role="group" aria-label="Example citations">
          {example.references.map((item, index) => (
            <Button
              key={item.label}
              type="button"
              size="sm"
              variant={selected === index ? "default" : "outline"}
              aria-pressed={selected === index}
              onClick={() => setSelected(index)}
              className="min-h-9 rounded-sm font-mono text-xs"
            >
              {item.label}<ArrowDownRight aria-hidden="true" />
            </Button>
          ))}
        </div>
      </div>
      <div className="min-w-0 rotate-0 border border-[#d2bca0] bg-[#fff7df] px-3 py-3 text-[#35251e] shadow-[3px_3px_0_#d7bc9f] sm:rotate-1 sm:px-4" aria-live="polite">
        <p className="border-b border-[#ddcbae] pb-2 font-mono text-[10px] uppercase tracking-wide wrap-anywhere">{example.filename} / {reference.label}</p>
        <p className="mb-2 mt-3 font-display text-lg leading-tight">{reference.heading}</p>
        <PointerHighlight key={reference.label}>
          <p className="text-xs leading-relaxed sm:text-sm">{reference.excerpt}</p>
        </PointerHighlight>
      </div>
    </div>
  );
}

export default function CitationDemo() {
  return (
    <section id="demo" aria-label="Interactive citation demo" className="demo-print min-w-0 scroll-mt-24">
      <div className="relative rounded-lg border border-border-subtle bg-surface text-foreground shadow-[8px_10px_0_rgb(44_21_13/0.25)] sm:shadow-[13px_16px_0_rgb(44_21_13/0.27)]">
        <div className="flex items-center justify-between gap-2 border-b border-border-subtle px-3 py-3 sm:px-4">
          <span className="flex items-center gap-2 text-sm font-semibold"><PanelsTopLeft size={16} aria-hidden="true" /> Workspace preview</span>
          <span className="font-mono text-[10px] uppercase tracking-wide text-muted">Sample data</span>
        </div>
        <Tabs defaultValue={examples[0].name} className="gap-0">
          <TabsList aria-label="Example source format" className="mx-3 mt-3 grid w-auto grid-cols-3 rounded border border-border-subtle bg-surface-2 p-1 group-data-[orientation=horizontal]/tabs:h-auto sm:mx-4">
            {examples.map(({ icon: Icon, name }) => (
              <TabsTrigger key={name} value={name} className="min-h-9 gap-1 rounded-sm px-1.5 text-xs data-[state=active]:bg-surface data-[state=active]:text-foreground sm:gap-2 sm:text-sm"><Icon aria-hidden="true" />{name}</TabsTrigger>
            ))}
          </TabsList>
          {examples.map((example) => (
            <TabsContent key={example.name} value={example.name} className="min-w-0 focus-visible:outline-2 focus-visible:outline-ring">
              <Example example={example} />
            </TabsContent>
          ))}
        </Tabs>
      </div>
      <p className="relative mt-5 font-mono text-[11px] font-medium text-[#351a12] sm:mt-6">Select a citation to open its source excerpt.</p>
    </section>
  );
}
