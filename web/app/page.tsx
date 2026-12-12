import Link from "next/link";
import { ArrowUpRight, Files, MessageSquare, ScanLine } from "lucide-react";
import Navbar from "@/components/landing/Navbar";
import Hero from "@/components/landing/Hero";
import { Button } from "@/components/ui/button";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

const workflow = [
  { icon: Files, title: "Bring your sources", description: "Add a PDF, Word document, slide deck, plain text, or YouTube transcript." },
  { icon: MessageSquare, title: "Ask a specific question", description: "Summarize one source or compare across the files you select." },
  { icon: ScanLine, title: "Check the evidence", description: "Open a citation to see the original passage, page, or video timestamp." },
];

const questions = [
  { question: "What can I upload?", answer: "Docify supports PDF, DOCX, PPTX, and TXT. You can also paste text directly or import a YouTube transcript." },
  { question: "What if YouTube blocks an import?", answer: "If YouTube shows a transcript for the video, copy it and use Paste a transcript instead in the Sources drawer. Include timestamps if you want timestamp citations." },
  { question: "Can other users see my documents?", answer: "Your files and chat history are scoped to your signed-in account. Each question searches the sources selected in your workspace." },
  { question: "How do I check an answer?", answer: "Open a citation beside the claim and read the source passage. If a source doesn’t answer the question, try selecting another document with the relevant information." },
];

export default function Home() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <Navbar />
      <main>
        <Hero />
        <section id="how-it-works" className="scroll-mt-8 border-y border-border-subtle bg-surface">
          <div className="mx-auto max-w-[1440px] px-4 py-11 sm:px-8 sm:py-14 lg:px-10">
            <h2 className="font-display text-3xl tracking-tight sm:text-5xl">From source to answer</h2>
            <ol className="mt-6 grid gap-px overflow-hidden border border-border-subtle bg-border-subtle md:grid-cols-3">
              {workflow.map(({ icon: Icon, title, description }) => (
                <li key={title} className="bg-surface p-4 sm:p-6">
                  <Icon className="mb-3 size-5 text-accent" aria-hidden="true" />
                  <h3 className="text-base font-semibold">{title}</h3>
                  <p className="mt-1 max-w-[34ch] text-sm leading-relaxed text-muted">{description}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>
        <section id="faq" className="mx-auto grid max-w-[1440px] scroll-mt-8 gap-5 px-4 py-12 sm:px-8 sm:py-16 lg:grid-cols-[0.75fr_1.25fr] lg:px-10">
          <div>
            <h2 className="font-display text-3xl tracking-tight sm:text-5xl">Questions about Docify</h2>
            <Button asChild variant="link" className="mt-3 h-10 px-0">
              <Link href="/workspace">Open workspace <ArrowUpRight aria-hidden="true" /></Link>
            </Button>
          </div>
          <Accordion type="single" collapsible className="min-w-0 border-t border-border-subtle">
            {questions.map(({ question, answer }) => (
              <AccordionItem key={question} value={question} className="border-border-subtle last:border-b">
                <AccordionTrigger className="py-4 text-base font-semibold hover:no-underline">{question}</AccordionTrigger>
                <AccordionContent className="max-w-prose text-sm leading-relaxed text-muted">{answer}</AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </section>
      </main>
      <footer className="border-t border-border-subtle">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-5 text-sm text-muted sm:px-8 lg:px-10">
          <Link className="font-display text-xl text-foreground" href="/">Docify</Link>
          <a className="hover:text-foreground hover:underline" href="https://github.com/100NikhilBro/docify">View source on GitHub</a>
        </div>
      </footer>
    </div>
  );
}
