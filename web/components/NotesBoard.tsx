"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { ArrowUpRight, MousePointer2, Square, Trash2, Type, X } from "lucide-react";
import { Button } from "@/components/ui/button";

type Point = [number, number];
type Tool = "select" | "text" | "box" | "arrow";
type Item = {
  id: string;
  kind: Exclude<Tool, "select">;
  color: string;
  start: Point;
  end: Point;
  text?: string;
  source?: string;
};
type Board = { items: Item[]; strokes: Point[][] };
type Capture = { text: string; source: string };

const colors = [
  { name: "Ink", value: "#292625" },
  { name: "Purple", value: "#6452bf" },
  { name: "Blue", value: "#25609a" },
  { name: "Green", value: "#287052" },
  { name: "Red", value: "#a23748" },
];

const tools = [
  { value: "select", label: "Select and move", icon: MousePointer2 },
  { value: "text", label: "Text", icon: Type },
  { value: "box", label: "Box", icon: Square },
  { value: "arrow", label: "Arrow", icon: ArrowUpRight },
] as const;

function textItem(note: Capture, index: number): Item {
  const start: Point = [25 + (index % 3) * 325, 25 + Math.floor(index / 3) * 135];
  return { id: crypto.randomUUID(), kind: "text", color: colors[0].value, start, end: start, ...note };
}

function loadBoard(key: string): Board {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "null");
    if (!value || !Array.isArray(value.strokes)) return { items: [], strokes: [] };
    if (Array.isArray(value.items)) return { items: value.items, strokes: value.strokes };
    if (Array.isArray(value.notes)) {
      return {
        items: value.notes.map((note: Capture & { id: string }, index: number) => ({
          ...textItem(note, index), id: note.id,
        })),
        strokes: value.strokes,
      };
    }
  } catch {
    // An unreadable browser entry starts with an empty board.
  }
  return { items: [], strokes: [] };
}

function Geometry({ item }: { item: Item }) {
  const [x, y] = item.start;
  const [endX, endY] = item.end;
  if (item.kind === "box") {
    return <rect x={Math.min(x, endX)} y={Math.min(y, endY)}
      width={Math.abs(endX - x)} height={Math.abs(endY - y)}
      fill={item.color} fillOpacity=".06" stroke={item.color} strokeWidth="2" vectorEffect="non-scaling-stroke" />;
  }
  const angle = Math.atan2(endY - y, endX - x);
  const wing = (offset: number) => `${endX - 17 * Math.cos(angle + offset)},${endY - 17 * Math.sin(angle + offset)}`;
  return <>
    <line x1={x} y1={y} x2={endX} y2={endY} stroke="transparent" strokeWidth="14" vectorEffect="non-scaling-stroke" />
    <path d={`M${x},${y} L${endX},${endY} M${wing(-0.48)} L${endX},${endY} L${wing(0.48)}`}
      fill="none" stroke={item.color} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />
  </>;
}

export default function NotesBoard({ account, capture, onClose }: {
  account: string;
  capture?: Capture;
  onClose: () => void;
}) {
  const key = `docify-notes:${account}`;
  const [{ initial, captured }] = useState(() => {
    const initial = loadBoard(key);
    const captured = capture ? textItem(capture, initial.items.length) : undefined;
    return { initial, captured };
  });
  const [board, setBoard] = useState<Board>(() => captured
    ? { ...initial, items: [...initial.items, captured] } : initial);
  const [selectedId, setSelectedId] = useState(captured?.id ?? "");
  const [tool, setTool] = useState<Tool>("select");
  const [color, setColor] = useState(colors[0].value);
  const [preview, setPreview] = useState<Item | null>(null);
  const [saveError, setSaveError] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const gesture = useRef<{ pointer: number; anchor: Point; item: Item; moving: boolean } | null>(null);
  const selected = board.items.find((item) => item.id === selectedId);
  const canvasHeight = board.items.reduce((height, item) => Math.max(height, Math.max(item.start[1], item.end[1]) + 110), 600);

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  useEffect(() => {
    if (!captured) return;
    try {
      localStorage.setItem(key, JSON.stringify({ ...initial, items: [...initial.items, captured] }));
    } catch {
      queueMicrotask(() => setSaveError(true));
    }
  }, [captured, initial, key]);

  function save(items: Item[]) {
    const next = { ...board, items };
    setBoard(next);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setSaveError(false);
    } catch {
      setSaveError(true);
    }
  }

  function update(item: Item) {
    save(board.items.map((entry) => entry.id === item.id ? item : entry));
  }

  function addText(start: Point) {
    const origin: Point = [Math.min(start[0], 675), start[1]];
    const item: Item = {
      id: crypto.randomUUID(), kind: "text", color,
      start: origin, end: origin, text: "",
    };
    save([...board.items, item]);
    setTool("select");
    setSelectedId(item.id);
    requestAnimationFrame(() => editor.current?.focus());
  }

  function point(event: PointerEvent<HTMLDivElement>): Point {
    const rect = event.currentTarget.getBoundingClientRect();
    return [
      Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * 1000),
      Math.round(Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)) * canvasHeight),
    ];
  }

  function begin(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || gesture.current) return;
    const start = point(event);
    if (tool === "text") {
      addText(start);
      return;
    }
    const id = (event.target as Element).closest("[data-board-item]")?.getAttribute("data-board-item");
    const existing = board.items.find((item) => item.id === id);
    if (tool === "select") {
      setSelectedId(existing?.id ?? "");
      if (!existing) return;
      setColor(existing.color);
      gesture.current = { pointer: event.pointerId, anchor: start, item: existing, moving: true };
    } else {
      const item: Item = { id: crypto.randomUUID(), kind: tool, color, start, end: start };
      gesture.current = { pointer: event.pointerId, anchor: start, item, moving: false };
      setPreview(item);
    }
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function gestureItem(active: NonNullable<typeof gesture.current>, end: Point): Item {
    if (!active.moving) return { ...active.item, end };
    const { item, anchor } = active;
    const maxX = item.kind === "text" ? 675 : 1000;
    const maxY = canvasHeight - (item.kind === "text" ? 90 : 0);
    const dx = Math.max(-Math.min(item.start[0], item.end[0]),
      Math.min(maxX - Math.max(item.start[0], item.end[0]), end[0] - anchor[0]));
    const dy = Math.max(-Math.min(item.start[1], item.end[1]),
      Math.min(maxY - Math.max(item.start[1], item.end[1]), end[1] - anchor[1]));
    const shift = ([x, y]: Point): Point => [x + dx, y + dy];
    return { ...item, start: shift(item.start), end: shift(item.end) };
  }

  function finish(event: PointerEvent<HTMLDivElement>, commit: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    gesture.current = null;
    setPreview(null);
    if (!commit) return;
    const item = gestureItem(active, point(event));
    if (active.moving) {
      if (item.start.join() !== active.item.start.join() || item.end.join() !== active.item.end.join()) update(item);
      return;
    }
    if (Math.hypot(item.end[0] - item.start[0], item.end[1] - item.start[1]) < 8) return;
    save([...board.items, item]);
    setSelectedId(item.id);
    setTool("select");
  }

  const displayed = preview
    ? [...board.items.filter((item) => item.id !== preview.id), preview]
    : board.items;

  return (
    <dialog ref={dialog} aria-labelledby="notes-board-title" onClose={onClose}
      className="fixed inset-0 m-auto max-h-[min(94dvh,56rem)] w-[min(calc(100%-1rem),64rem)] overflow-y-auto overscroll-contain rounded-xl border border-border-subtle bg-surface text-foreground shadow-xl backdrop:bg-black/35">
      <header className="flex items-center justify-between gap-3 border-b border-border-subtle px-4 py-3 sm:px-6">
        <div>
          <h2 id="notes-board-title" className="text-base font-semibold">Notes board</h2>
          <p className="text-xs text-muted">Saved in this browser for your account</p>
        </div>
        <Button autoFocus type="button" variant="ghost" size="icon-lg" aria-label="Close notes board" onClick={() => dialog.current?.close()}><X /></Button>
      </header>
      <div className="space-y-3 p-3 sm:p-5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div role="group" aria-label="Canvas tools" className="flex gap-1">
            {tools.map(({ value, label, icon: Icon }) => (
              <Button key={value} type="button" size="icon-lg" variant={tool === value ? "default" : "outline"}
                aria-label={label} aria-pressed={tool === value} title={label} onClick={() => setTool(value)}><Icon /></Button>
            ))}
          </div>
          <div role="group" aria-label="Canvas colors" className="flex gap-1">
            {colors.map(({ name, value }) => (
              <button key={value} type="button" aria-label={name} aria-pressed={color === value}
                className="grid size-9 place-items-center rounded-full border border-transparent aria-pressed:border-foreground"
                onClick={() => {
                  setColor(value);
                  if (tool === "select" && selected) update({ ...selected, color: value });
                }}>
                <span aria-hidden="true" className="size-4 rounded-full" style={{ background: value }} />
              </button>
            ))}
          </div>
          <Button disabled={!selected} type="button" size="icon-lg" variant="ghost" aria-label="Delete selected item" title="Delete selected item"
            onClick={() => {
              save(board.items.filter((item) => item.id !== selectedId));
              setSelectedId("");
            }}><Trash2 /></Button>
        </div>
        {saveError && <p role="alert" className="text-sm text-danger">Browser storage is unavailable. Copy your notes before closing.</p>}
        <div aria-label="Notes canvas" className={`notes-sketch relative min-h-64 touch-none overflow-hidden rounded-lg border border-border-subtle bg-surface-2 ${tool === "select" ? "cursor-default" : "cursor-crosshair"}`}
          style={{ aspectRatio: `1000 / ${canvasHeight}` }}
          onPointerDown={begin}
          onPointerMove={(event) => {
            const active = gesture.current;
            if (active?.pointer === event.pointerId) setPreview(gestureItem(active, point(event)));
          }}
          onPointerUp={(event) => finish(event, true)}
          onPointerCancel={(event) => finish(event, false)}
          onLostPointerCapture={(event) => finish(event, false)}>
          <svg aria-hidden="true" className="absolute inset-0 size-full" viewBox={`0 0 1000 ${canvasHeight}`} preserveAspectRatio="none">
            {board.strokes.map((stroke, index) => stroke.length === 1
              ? <circle key={index} cx={stroke[0][0]} cy={stroke[0][1]} r="4" fill="var(--accent)" />
              : <polyline key={index} points={stroke.map((entry) => entry.join(",")).join(" ")} fill="none" stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
            {displayed.filter((item) => item.kind !== "text").map((item) => (
              <g key={item.id} data-board-item={item.id}
                className={item.id === selectedId ? "drop-shadow-[0_0_2px_currentColor]" : undefined}>
                <Geometry item={item} />
              </g>
            ))}
          </svg>
          {displayed.filter((item) => item.kind === "text").map((item) => (
            <button key={item.id} type="button" data-board-item={item.id}
              aria-pressed={item.id === selectedId}
              onClick={() => { if (tool === "select") { setSelectedId(item.id); setColor(item.color); } }}
              className="absolute w-[31%] rounded border border-transparent px-1 py-0.5 text-left text-xs leading-snug wrap-anywhere aria-pressed:border-current sm:text-sm"
              style={{ left: `${item.start[0] / 10}%`, top: `${item.start[1] * 100 / canvasHeight}%`, color: item.color }}>
              <span className="line-clamp-4 whitespace-pre-wrap">{item.text || "Empty text"}</span>
            </button>
          ))}
          {board.items.length === 0 && board.strokes.length === 0 && !preview && (
            <p className="pointer-events-none absolute inset-x-4 top-1/2 -translate-y-1/2 text-center text-sm text-muted">Choose Text, Box, or Arrow to start.</p>
          )}
        </div>
        {selected?.kind === "text" && (
          <label className="block space-y-1 text-sm">
            <span>{selected.source || "Edit canvas text"}</span>
            <textarea ref={editor} value={selected.text ?? ""} maxLength={20000} rows={3}
              onChange={(event) => update({ ...selected, text: event.target.value })}
              className="w-full resize-y rounded-md border border-border-subtle bg-surface p-2 text-base focus-visible:outline-accent" />
          </label>
        )}
        <p className="text-xs text-muted">Tap to place text. Drag to draw boxes and arrows. Use Select to move or edit items.</p>
        <button className="sr-only focus:not-sr-only" type="button" onClick={() => addText([25, 25])}>Add text using keyboard</button>
      </div>
    </dialog>
  );
}
