"use client";

import { motion, useReducedMotion } from "framer-motion";
import { MousePointer2 } from "lucide-react";
import type { ReactNode } from "react";

// Adapted from Aceternity UI's Pointer Highlight. Insets anchor the
// annotation to the excerpt as the source panel changes width.
export function PointerHighlight({ children }: { children: ReactNode }) {
  const reduced = useReducedMotion();

  return (
    <div className="relative border border-[#9a3a20] bg-[#ffe8ad] px-3 py-2 text-[#442419]">
      {children}
      <motion.span
        aria-hidden="true"
        className="pointer-events-none absolute -right-2 -bottom-3 text-[#9a3a20]"
        initial={reduced ? false : { opacity: 0, x: -12, y: -8 }}
        animate={{ opacity: 1, x: 0, y: 0 }}
        transition={{ duration: 0.28 }}
      >
        <MousePointer2 size={18} fill="#ff865d" />
      </motion.span>
    </div>
  );
}
