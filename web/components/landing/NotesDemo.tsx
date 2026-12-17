"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { motion, useInView, useReducedMotion } from "framer-motion";
import { ArrowRight, FileText, NotebookPen, Pause, Play, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";

const steps = [
  { title: "Select an excerpt", description: "Highlight the part of an answer you want to keep." },
  { title: "Save to notes", description: "The excerpt becomes editable text on your Notes board." },
  { title: "Connect it", description: "Add another note and draw an arrow to show how the ideas relate." },
];

export default function NotesDemo() {
  const root = useRef<HTMLElement>(null);
  const visible = useInView(root, { once: true, amount: 0.2 });
  const reduce = useReducedMotion();
  const [step, setStep] = useState(0);
  const [playback, setPlayback] = useState<"auto" | "playing" | "paused">("auto");
  const playing = visible && !reduce && playback !== "paused" && step < steps.length - 1;

  useEffect(() => {
    if (!playing) return;
    const advance = setTimeout(() => setStep((index) => Math.min(index + 1, steps.length - 1)), 2700);
    return () => clearTimeout(advance);
  }, [playing, step]);

  const finished = step === steps.length - 1;

  return (
    <section id="notes-demo" ref={root} aria-labelledby="notes-demo-title" className="scroll-mt-24 border-y border-border-subtle bg-surface/55 px-4 py-14 sm:px-6 sm:py-20">
      <div className="mx-auto max-w-6xl">
        <div className="grid items-end gap-4 sm:grid-cols-[1fr_auto]">
          <div>
            <h2 id="notes-demo-title" className="font-display text-3xl font-semibold tracking-tight sm:text-5xl">From answer to diagram</h2>
            <p className="mt-3 max-w-prose text-sm leading-relaxed text-muted sm:text-base">Keep a passage from chat, then arrange it with text, boxes, and arrows on your Notes board.</p>
          </div>
          <Button asChild variant="outline" className="h-11 w-fit rounded-xl border-border-subtle bg-surface">
            <Link href="/workspace">Open workspace <ArrowRight aria-hidden="true" /></Link>
          </Button>
        </div>

        <div className="mt-6 overflow-hidden rounded-2xl border border-border-subtle bg-surface shadow-[var(--shadow-card)] sm:mt-8">
          <div className="grid divide-y divide-border-subtle md:grid-cols-[minmax(0,.85fr)_minmax(0,1.15fr)] md:divide-x md:divide-y-0">
            <div className="space-y-4 p-4 sm:p-6">
              <div className="flex items-center gap-2 text-sm font-semibold"><FileText size={17} className="text-accent" /> Sample conversation</div>
              <p className="rounded-lg bg-surface-2 p-3 text-sm">What should we do before the fieldwork visit?</p>
              <p className="text-sm leading-relaxed">
                <mark className={`rounded-sm px-0.5 text-foreground ${step === 0 ? "bg-[var(--demo-amber)]/20" : "bg-transparent"}`}>Send the consent form before booking interviews.</mark>{" "}The coordinator reviews it first.
              </p>
              <p className="font-mono text-xs text-muted">Fieldwork handbook · p. 08</p>
              <Button type="button" variant={step === 0 ? "default" : "outline"} className="h-10"
                onClick={() => { setPlayback("paused"); setStep(Math.max(step, 1)); }}>
                <NotebookPen aria-hidden="true" /> {step === 0 ? "Save to notes" : "Saved to notes"}
              </Button>
            </div>

            <div className="notes-sketch flex min-h-56 min-w-0 flex-col bg-background p-4 sm:p-6">
              <div className="flex items-center gap-2 text-sm font-semibold"><NotebookPen size={17} className="text-accent" /> Notes board preview</div>
              <div className="grid flex-1 auto-cols-fr grid-cols-[minmax(0,1fr)_24px_minmax(0,1fr)] items-center gap-1 py-4 sm:gap-2">
                {step === 0 ? (
                  <p className="col-span-3 text-center text-sm text-muted">The saved excerpt will appear here.</p>
                ) : (
                  <>
                    <motion.div className="rounded-md border border-[var(--demo-violet)]/45 bg-surface p-2 text-xs leading-relaxed shadow-sm sm:p-3 sm:text-sm"
                      initial={reduce ? false : { opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: reduce ? 0 : 0.32 }}>
                      Send the consent form before booking interviews.
                    </motion.div>
                    {step === 2 && (
                      <>
                        <svg viewBox="0 0 24 18" className="w-full text-[var(--demo-blue)]" aria-hidden="true">
                          <motion.path d="M2 9h19m-6-6 6 6-6 6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"
                            initial={reduce ? false : { pathLength: 0 }}
                            animate={{ pathLength: 1 }}
                            transition={{ duration: reduce ? 0 : 0.35 }} />
                        </svg>
                        <motion.div className="rounded-md border border-border-subtle bg-surface p-2 text-xs leading-relaxed sm:p-3 sm:text-sm"
                          initial={reduce ? false : { opacity: 0, x: 8 }}
                          animate={{ opacity: 1, x: 0 }}
                          transition={{ duration: reduce ? 0 : 0.26, delay: reduce ? 0 : 0.22 }}>
                          Book interviews after approval.
                        </motion.div>
                      </>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>

          <div className="border-t border-border-subtle p-4 sm:p-5">
            <div role="group" aria-label="Notes demo steps" className="flex flex-wrap items-center gap-2">
              {steps.map(({ title }, index) => (
                <Button key={title} type="button" variant={step === index ? "default" : "outline"}
                  aria-pressed={step === index} className="h-10"
                  onClick={() => { setPlayback("paused"); setStep(index); }}>
                  {index + 1}. {title}
                </Button>
              ))}
              {!reduce && (
                <Button type="button" variant="ghost" className="h-10 sm:ml-auto" onClick={() => {
                  if (finished) { setStep(0); setPlayback("playing"); }
                  else setPlayback(playing ? "paused" : "playing");
                }}>
                  {finished ? <RotateCcw aria-hidden="true" /> : playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
                  {finished ? "Replay" : playing ? "Pause" : "Play"}
                </Button>
              )}
            </div>
            <p className="mt-3 text-sm text-muted" aria-live={playing ? "off" : "polite"}>{steps[step].description}</p>
          </div>
        </div>
      </div>
    </section>
  );
}
