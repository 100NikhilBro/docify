import type { Metadata } from "next";
import { DM_Sans, Fraunces, JetBrains_Mono } from "next/font/google";
import { ClerkProvider } from "@clerk/nextjs";
import "./globals.css";

const body = DM_Sans({
  variable: "--font-body",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const display = Fraunces({
  variable: "--font-display",
  subsets: ["latin"],
  weight: ["500", "600", "700"],
});

const mono = JetBrains_Mono({
  variable: "--font-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
});

export const metadata: Metadata = {
  title: "Docify | Understand Your Documents Better",
  description:
    "Ask your PDFs, Word docs, slide decks, and YouTube videos — get clear answers with page-exact citations.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
      <html
        lang="en"
        suppressHydrationWarning
        className={`${body.variable} ${display.variable} ${mono.variable} h-full antialiased`}
      >
        <body className="min-h-full flex flex-col bg-background text-foreground">
          <script dangerouslySetInnerHTML={{ __html: `try {
            const saved = localStorage.getItem("docify-workspace-theme");
            if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
          } catch {}` }} />
          <ClerkProvider afterSignOutUrl="/" appearance={{ variables: {
            colorPrimary: "var(--accent)",
            colorPrimaryForeground: "var(--accent-foreground)",
            colorBackground: "var(--surface)",
            colorForeground: "var(--foreground)",
            colorMutedForeground: "var(--muted)",
            colorInput: "var(--surface-2)",
            colorInputForeground: "var(--foreground)",
            colorBorder: "var(--border-subtle)",
          } }}>
            {children}
          </ClerkProvider>
        </body>
      </html>
  );
}
