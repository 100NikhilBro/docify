"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { Pencil, Plus, Trash2, Undo2, X } from "lucide-react";
import { Button } from "@/components/ui/button";

type Note = { id: string; text: string; source?: string };
type Point = [number, number];
type Board = { notes: Note[]; strokes: Point[][] };

const emptyBoard: Board = { notes: [], strokes: [] };

function loadBoard(key: string): Board {
  try {
    const stored = localStorage.getItem(key);
    const parsed = stored ? JSON.parse(stored) : null;
    return Array.isArray(parsed?.notes) && Array.isArray(parsed?.strokes) ? parsed : emptyBoard;
  } catch {
    return emptyBoard;
  }
}

export default function NotesBoard({ account, capture, onClose }: {
  account: string;
  capture?: { text: string; source: string };
  onClose: () => void;
}) {
  const key = `docify-notes:${account}`;
  const [board, setBoard] = useState(() => loadBoard(key));
  const [draft, setDraft] = useState<Point[]>([]);
  const [saveError, setSaveError] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const currentStroke = useRef<{ pointer: number; points: Point[] } | null>(null);

  function save(next: Board) {
    setBoard(next);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setSaveError(false);
    } catch {
      setSaveError(true);
    }
  }

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  const captureSaved = useRef(false);
  useEffect(() => {
    if (!capture || captureSaved.current) return;
    captureSaved.current = true;
    // The capture is supplied when the dialog opens.
    const existing = loadBoard(key);
    const next = {
      ...existing,
      notes: [...existing.notes, { id: crypto.randomUUID(), text: capture.text, source: capture.source }],
    };
    try {
      localStorage.setItem(key, JSON.stringify(next));
    } catch {
      // Preserve the capture in memory and let the user copy it if storage is full.
      queueMicrotask(() => setSaveError(true));
    }
    queueMicrotask(() => setBoard(next));
  }, [capture, key]);

  function position(event: PointerEvent<SVGSVGElement>): Point {
    const rect = event.currentTarget.getBoundingClientRect();
    return [
      Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * 1000),
      Math.round(Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)) * 600),
    ];
  }

  function endStroke(event: PointerEvent<SVGSVGElement>, commit: boolean) {
    if (currentStroke.current?.pointer !== event.pointerId) return;
    const points = currentStroke.current.points;
    currentStroke.current = null;
    setDraft([]);
    if (commit) save({ ...board, strokes: [...board.strokes, points] });
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby="notes-board-title"
      onClose={onClose}
      className="fixed inset-0 m-auto max-h-[min(90dvh,52rem)] w-[min(calc(100%-1rem),56rem)] overflow-y-auto overscroll-contain rounded-xl border border-border-subtle bg-surface text-foreground shadow-xl backdrop:bg-black/35"
    >
      <header className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border-subtle bg-surface px-4 py-3 sm:px-6">
        <div>
          <h2 id="notes-board-title" className="text-base font-semibold">Notes board</h2>
          <p className="text-xs text-muted">Saved in this browser for your account</p>
        </div>
        <Button autoFocus type="button" variant="ghost" size="icon-lg" aria-label="Close notes board" onClick={() => dialog.current?.close()}><X /></Button>
      </header>
      {saveError && <p role="alert" className="px-4 py-2 text-sm text-danger">Browser storage is unavailable. Copy your notes before closing.</p>}
      <div className="grid gap-5 p-4 md:grid-cols-2 sm:p-6">
        <section className="min-w-0 space-y-3" aria-label="Notes">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">Notes</h3>
            <Button type="button" variant="outline" onClick={() => save({
              ...board, notes: [...board.notes, { id: crypto.randomUUID(), text: "" }],
            })}><Plus /> Add note</Button>
          </div>
          {board.notes.length === 0 && <p className="text-sm text-muted">Add a note or save an excerpt from an answer.</p>}
          {board.notes.map((note, index) => (
            <article className="rounded-md border border-border-subtle bg-surface-2 p-3" key={note.id}>
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className="truncate text-xs text-muted" title={note.source}>{note.source || `Note ${index + 1}`}</span>
                <Button type="button" variant="ghost" size="icon" aria-label={`Delete note ${index + 1}`} onClick={() => save({
                  ...board, notes: board.notes.filter((item) => item.id !== note.id),
                })}><Trash2 /></Button>
              </div>
              <textarea
                aria-label={`Note ${index + 1}`}
                rows={4}
                value={note.text}
                maxLength={20000}
                onChange={(event) => save({
                  ...board, notes: board.notes.map((item) => item.id === note.id ? { ...item, text: event.target.value } : item),
                })}
                placeholder="Write a note…"
                className="w-full resize-y rounded-md border border-border-subtle bg-surface p-2 text-base placeholder:text-muted focus-visible:outline-accent sm:text-sm"
              />
            </article>
          ))}
        </section>
        <section className="min-w-0" aria-labelledby="sketch-title">
          <div className="mb-3 flex items-center justify-between">
            <h3 id="sketch-title" className="flex items-center gap-2 text-sm font-semibold"><Pencil size={15} /> Sketch</h3>
            <Button type="button" variant="outline" disabled={!board.strokes.length} onClick={() => save({
              ...board, strokes: board.strokes.slice(0, -1),
            })}><Undo2 /> Undo stroke</Button>
          </div>
          <svg
            aria-label="Freehand sketch canvas"
            role="img"
            viewBox="0 0 1000 600"
            preserveAspectRatio="none"
            className="notes-sketch aspect-[5/3] w-full touch-none cursor-crosshair rounded-md border border-border-subtle bg-surface-2 text-accent"
            onPointerDown={(event) => {
              if (currentStroke.current || event.button !== 0) return;
              event.currentTarget.setPointerCapture(event.pointerId);
              const points = [position(event)];
              currentStroke.current = { pointer: event.pointerId, points };
              setDraft(points);
            }}
            onPointerMove={(event) => {
              const stroke = currentStroke.current;
              if (!stroke || stroke.pointer !== event.pointerId || stroke.points.length >= 2000) return;
              stroke.points = [...stroke.points, position(event)];
              setDraft(stroke.points);
            }}
            onPointerUp={(event) => endStroke(event, true)}
            onPointerCancel={(event) => endStroke(event, false)}
            onLostPointerCapture={(event) => endStroke(event, false)}
          >
            {[...board.strokes, draft].map((stroke, index) => stroke.length === 1
              ? <ellipse key={index} cx={stroke[0][0]} cy={stroke[0][1]} rx="4" ry="4" fill="currentColor" />
              : <polyline key={index} points={stroke.map((point) => point.join(",")).join(" ")} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />)}
          </svg>
        </section>
      </div>
    </dialog>
  );
}
