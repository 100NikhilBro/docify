"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { ArrowUpRight, MousePointer2, Pencil, Square, Trash2, Type, X } from "lucide-react";
import { Button } from "@/components/ui/button";

type Point = [number, number];
type Tool = "select" | "text" | "box" | "arrow" | "pen";
type Item = {
  id: string;
  kind: Exclude<Tool, "select">;
  color: string;
  start: Point;
  end: Point;
  points?: Point[];
  text?: string;
  source?: string;
};
type Board = { items: Item[] };
type Capture = { text: string; source: string };
type Corner = "nw" | "ne" | "sw" | "se";
type Gesture = {
  pointer: number;
  anchor: Point;
  item: Item;
  mode: "draw" | "move" | Corner;
  dragged: boolean;
};

const corners: Corner[] = ["nw", "ne", "sw", "se"];

const colors = [
  { name: "Ink", value: "#292625" },
  { name: "Purple", value: "#6452bf" },
  { name: "Blue", value: "#25609a" },
  { name: "Green", value: "#287052" },
  { name: "Red", value: "#a23748" },
];

function visibleColor(color: string) {
  const name = colors.find((entry) => entry.value === color)?.name.toLowerCase();
  if (name === "ink") return "var(--foreground)";
  return name ? `var(--board-${name}, ${color})` : "var(--foreground)";
}

const tools = [
  { value: "select", label: "Select and move", icon: MousePointer2 },
  { value: "text", label: "Text", icon: Type },
  { value: "box", label: "Box", icon: Square },
  { value: "arrow", label: "Arrow", icon: ArrowUpRight },
  { value: "pen", label: "Freehand pen", icon: Pencil },
] as const;

function textItem(note: Capture, index: number): Item {
  const start: Point = [25 + (index % 3) * 325, 25 + Math.floor(index / 3) * 135];
  return { id: crypto.randomUUID(), kind: "text", color: colors[0].value, start, end: start, ...note };
}

function loadBoard(key: string): Board {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "null");
    if (!value) return { items: [] };
    const items: Item[] = Array.isArray(value.items) ? value.items
      : Array.isArray(value.notes) ? value.notes.map((note: Capture & { id: string }, index: number) => ({
        ...textItem(note, index), id: note.id,
      })) : [];
    const sketches: Item[] = Array.isArray(value.strokes)
      ? value.strokes.filter((points: Point[]) => points.length).map((points: Point[]) => ({
        id: crypto.randomUUID(), kind: "pen", color: colors[1].value,
        start: points[0], end: points[points.length - 1], points,
      })) : [];
    return { items: [...items, ...sketches] };
  } catch {
    return { items: [] };
  }
}

function bounds(item: Item) {
  return (item.points ?? [item.start, item.end]).reduce(([left, top, right, bottom], [x, y]) =>
    [Math.min(left, x), Math.min(top, y), Math.max(right, x), Math.max(bottom, y)],
    [Infinity, Infinity, -Infinity, -Infinity]);
}

function resizeBox(item: Item, corner: Corner, dx: number, dy: number, height: number): Item {
  const [left, top, right, bottom] = bounds(item);
  const minWidth = Math.min(24, right - left);
  const minHeight = Math.min(24, bottom - top);
  const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));
  const west = corner.endsWith("w");
  const north = corner.startsWith("n");
  return {
    ...item,
    start: [west ? clamp(left + dx, 0, right - minWidth) : left,
      north ? clamp(top + dy, 0, bottom - minHeight) : top],
    end: [west ? right : clamp(right + dx, left + minWidth, 1000),
      north ? bottom : clamp(bottom + dy, top + minHeight, height)],
  };
}

function Geometry({ item }: { item: Item }) {
  const [x, y] = item.start;
  const [endX, endY] = item.end;
  if (item.kind === "pen") {
    const points = item.points ?? [item.start, item.end];
    if (points.length === 1) return <circle cx={x} cy={y} r="4" fill="currentColor" />;
    const vertices = points.map((point) => point.join(",")).join(" ");
    return <>
      <polyline points={vertices} fill="none" stroke="transparent" strokeWidth="14" vectorEffect="non-scaling-stroke" />
      <polyline points={vertices} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />
    </>;
  }
  if (item.kind === "box") {
    return <rect x={Math.min(x, endX)} y={Math.min(y, endY)}
      width={Math.abs(endX - x)} height={Math.abs(endY - y)}
      fill="currentColor" fillOpacity=".06" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />;
  }
  const angle = Math.atan2(endY - y, endX - x);
  const wing = (offset: number) => `${endX - 17 * Math.cos(angle + offset)},${endY - 17 * Math.sin(angle + offset)}`;
  return <>
    <line x1={x} y1={y} x2={endX} y2={endY} stroke="transparent" strokeWidth="14" vectorEffect="non-scaling-stroke" />
    <path d={`M${x},${y} L${endX},${endY} M${wing(-0.48)} L${endX},${endY} L${wing(0.48)}`}
      fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />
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
  const [selectedIds, setSelectedIds] = useState<string[]>(captured ? [captured.id] : []);
  const [editingId, setEditingId] = useState("");
  const [tool, setTool] = useState<Tool>("select");
  const [color, setColor] = useState(colors[0].value);
  const [preview, setPreview] = useState<Item | null>(null);
  const [saveError, setSaveError] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const editable = selectedIds.length === 1
    ? board.items.find((item) => item.id === selectedIds[0] && (item.kind === "box" || item.kind === "text"))
    : undefined;
  const canvasHeight = board.items.reduce((height, item) => Math.max(height, bounds(item)[3] + 110), 600);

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
    setSelectedIds([item.id]);
    editText(item.id);
  }

  function editText(id: string) {
    setSelectedIds([id]);
    setEditingId(id);
    requestAnimationFrame(() => {
      editor.current?.focus();
    });
  }

  function removeSelection() {
    if (!selectedIds.length) return;
    save(board.items.filter((item) => !selectedIds.includes(item.id)));
    setSelectedIds([]);
    setEditingId("");
  }

  function point(event: Pick<PointerEvent<HTMLDivElement>, "currentTarget" | "clientX" | "clientY">): Point {
    const rect = event.currentTarget.getBoundingClientRect();
    return [
      Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * 1000),
      Math.round(Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)) * canvasHeight),
    ];
  }

  function begin(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || gesture.current || (event.target as Element).closest("textarea")) return;
    const start = point(event);
    if (tool === "text") {
      addText(start);
      return;
    }
    const target = event.target as Element;
    const id = target.closest("[data-board-item]")?.getAttribute("data-board-item");
    const existing = board.items.find((item) => item.id === id);
    if (tool === "select") {
      if (event.shiftKey && existing) {
        setSelectedIds((ids) => ids.includes(existing.id) ? ids.filter((id) => id !== existing.id) : [...ids, existing.id]);
        return;
      }
      setSelectedIds(existing ? [existing.id] : []);
      if (!existing) return;
      setColor(existing.color);
      const corner = target.closest<HTMLElement>("[data-resize]")?.dataset.resize as Corner | undefined;
      gesture.current = { pointer: event.pointerId, anchor: start, item: existing, mode: corner ?? "move", dragged: false };
      if (!corner) return;
    } else {
      const item: Item = { id: crypto.randomUUID(), kind: tool, color, start, end: start, points: tool === "pen" ? [start] : undefined };
      gesture.current = { pointer: event.pointerId, anchor: start, item, mode: "draw", dragged: true };
      setPreview(item);
    }
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function gestureItem(active: Gesture, end: Point): Item {
    if (active.mode === "draw") {
      const points = active.item.points;
      return { ...active.item, end, points: points && points.length < 2000 ? [...points, end] : points };
    }
    const { item, anchor } = active;
    if (active.mode !== "move") {
      return resizeBox(item, active.mode, end[0] - anchor[0], end[1] - anchor[1], canvasHeight);
    }
    const maxX = item.kind === "text" ? 675 : 1000;
    const maxY = canvasHeight - (item.kind === "text" ? 90 : 0);
    const [left, top, right, bottom] = bounds(item);
    const dx = Math.max(-left, Math.min(maxX - right, end[0] - anchor[0]));
    const dy = Math.max(-top, Math.min(maxY - bottom, end[1] - anchor[1]));
    const shift = ([x, y]: Point): Point => [x + dx, y + dy];
    return { ...item, start: shift(item.start), end: shift(item.end), points: item.points?.map(shift) };
  }

  function finish(event: PointerEvent<HTMLDivElement>, commit: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    gesture.current = null;
    setPreview(null);
    if (!commit || !active.dragged) return;
    const item = gestureItem(active, point(event));
    if (active.mode !== "draw") {
      if (item.start.join() !== active.item.start.join() || item.end.join() !== active.item.end.join()) update(item);
      return;
    }
    if (item.kind === "box" && (Math.abs(item.end[0] - item.start[0]) < 8
      || Math.abs(item.end[1] - item.start[1]) < 8)) return;
    if (item.kind !== "pen" && Math.hypot(item.end[0] - item.start[0], item.end[1] - item.start[1]) < 8) return;
    save([...board.items, item]);
    setSelectedIds([item.id]);
    setTool("select");
  }

  const displayed = preview
    ? [...board.items.filter((item) => item.id !== preview.id), preview]
    : board.items;

  return (
    <dialog ref={dialog} aria-labelledby="notes-board-title" onClose={onClose}
      onKeyDown={(event) => {
        if (event.target instanceof HTMLTextAreaElement || event.metaKey || event.ctrlKey || event.altKey) return;
        if (event.key === "F2" && editable) { event.preventDefault(); editText(editable.id); return; }
        if (event.key === "Delete" || event.key === "Backspace") {
          if (selectedIds.length) { event.preventDefault(); removeSelection(); }
          return;
        }
        const shortcut: Record<string, Tool> = { v: "select", t: "text", r: "box", a: "arrow", p: "pen" };
        const next = shortcut[event.key.toLowerCase()];
        if (next) setTool(next);
      }}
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
                  if (tool === "select" && selectedIds.length) save(board.items.map((item) => selectedIds.includes(item.id) ? { ...item, color: value } : item));
                }}>
                <span aria-hidden="true" className="size-4 rounded-full" style={{ background: value }} />
              </button>
            ))}
          </div>
          <Button type="button" size="sm" variant="outline" disabled={!editable}
            onClick={() => editable && editText(editable.id)}>Edit text</Button>
          <Button disabled={!selectedIds.length} type="button" size="icon-lg" variant="ghost" aria-label="Delete selection" title="Delete selection (Delete)"
            onClick={removeSelection}><Trash2 /></Button>
        </div>
        {saveError && <p role="alert" className="text-sm text-danger">Browser storage is unavailable. Copy your notes before closing.</p>}
        <div aria-label="Notes canvas" className={`notes-sketch relative min-h-64 w-full touch-none overflow-hidden rounded-lg border border-border-subtle bg-surface-2 ${tool === "select" ? "cursor-default" : "cursor-crosshair"}`}
          style={{ aspectRatio: `1000 / ${canvasHeight}` }}
          onPointerDown={begin}
          onDoubleClick={(event) => {
            const target = event.target as Element;
            if (tool !== "select" || target.closest("textarea, [data-resize]")) return;
            const id = target.closest("[data-board-item]")?.getAttribute("data-board-item");
            const item = board.items.find((entry) => entry.id === id);
            if (item?.kind === "text" || item?.kind === "box") editText(item.id);
            if (!item) addText(point(event));
          }}
          onPointerMove={(event) => {
            const active = gesture.current;
            if (active?.pointer !== event.pointerId) return;
            const end = point(event);
            if (!active.dragged) {
              if (Math.hypot(end[0] - active.anchor[0], end[1] - active.anchor[1]) < 5) return;
              active.dragged = true;
              event.currentTarget.setPointerCapture(event.pointerId);
            }
            const item = gestureItem(active, end);
            if (active.mode === "draw" && item.kind === "pen") active.item = item;
            setPreview(item);
          }}
          onPointerUp={(event) => finish(event, true)}
          onPointerLeave={(event) => {
            if (!event.currentTarget.hasPointerCapture(event.pointerId)) finish(event, false);
          }}
          onPointerCancel={(event) => finish(event, false)}
          onLostPointerCapture={(event) => finish(event, false)}>
          <svg className="absolute inset-0 size-full" viewBox={`0 0 1000 ${canvasHeight}`} preserveAspectRatio="none">
            {displayed.filter((item) => item.kind !== "text").map((item) => (
              <g key={item.id} data-board-item={item.id} style={{ color: visibleColor(item.color) }}
                aria-hidden={item.kind !== "box" || undefined} role={item.kind === "box" ? "button" : undefined}
                aria-label={item.kind === "box" ? item.text?.slice(0, 80) || "Unlabeled box" : undefined}
                aria-pressed={item.kind === "box" ? selectedIds.includes(item.id) : undefined}
                tabIndex={item.kind === "box" ? 0 : undefined}
                onKeyDown={(event) => {
                  if (item.kind === "box" && (event.key === "Enter" || event.key === " ")) {
                    event.preventDefault();
                    editText(item.id);
                  }
                }}>
                <Geometry item={item} />
                {selectedIds.includes(item.id) && (() => {
                  const [left, top, right, bottom] = bounds(item);
                  return <rect x={left - 8} y={top - 8} width={right - left + 16} height={bottom - top + 16}
                    fill="none" stroke="var(--accent)" strokeDasharray="4 4" strokeWidth="1.5"
                    vectorEffect="non-scaling-stroke" pointerEvents="none" />;
                })()}
              </g>
            ))}
          </svg>
          {displayed.filter((item) => item.kind === "text" || item.kind === "box").map((item) => {
            const box = item.kind === "box";
            const [left, top, right, bottom] = bounds(item);
            const style = {
              left: `${left / 10}%`, top: `${top * 100 / canvasHeight}%`,
              width: `${box ? (right - left) / 10 : 31}%`,
              height: box ? `${(bottom - top) * 100 / canvasHeight}%` : undefined,
              color: visibleColor(item.color),
            };
            if (editingId === item.id) {
              return <textarea key={item.id} ref={editor} aria-label={item.source || (box ? "Edit box text" : "Edit canvas text")} rows={box ? undefined : 4}
                value={item.text ?? ""} maxLength={20000} style={style}
                onChange={(event) => update({ ...item, text: event.target.value })}
                onBlur={() => setEditingId("")}
                onKeyDown={(event) => {
                  if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setEditingId(""); }
                  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) setEditingId("");
                }}
                className={`absolute z-20 resize-none rounded border border-accent bg-surface p-1 text-base leading-snug outline-none sm:text-sm ${box ? "text-center" : ""}`} />;
            }
            if (box) return item.text && <div key={item.id} aria-hidden="true" style={style}
              className="pointer-events-none absolute grid place-items-center overflow-hidden p-1 text-center text-xs leading-snug sm:text-sm">
              <span className="min-w-0 whitespace-pre-wrap wrap-anywhere">{item.text}</span>
            </div>;
            return <button key={item.id} type="button" data-board-item={item.id}
              aria-pressed={selectedIds.includes(item.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter") { event.preventDefault(); setSelectedIds([item.id]); editText(item.id); }
              }}
              className="absolute rounded border border-transparent px-1 py-0.5 text-left text-xs leading-snug wrap-anywhere aria-pressed:border-current sm:text-sm"
              style={style}>
              <span className="line-clamp-4 whitespace-pre-wrap">{item.text || "Empty text"}</span>
            </button>;
          })}
          {tool === "select" && editable?.kind === "box" && !editingId && displayed
            .filter((item) => item.id === editable.id).map((item) => {
              const [left, top, right, bottom] = bounds(item);
              return corners.map((corner) => <button key={corner} type="button" data-board-item={item.id} data-resize={corner}
                aria-label={`Resize box from ${corner === "nw" ? "top left" : corner === "ne" ? "top right" : corner === "sw" ? "bottom left" : "bottom right"}`}
                className="absolute z-10 grid size-7 -translate-x-1/2 -translate-y-1/2 place-items-center rounded focus-visible:outline-2 focus-visible:outline-accent"
                style={{
                  left: `${(corner.endsWith("w") ? left : right) / 10}%`,
                  top: `${(corner.startsWith("n") ? top : bottom) * 100 / canvasHeight}%`,
                  cursor: `${corner}-resize`,
                }}
                onKeyDown={(event) => {
                  const shift = event.shiftKey ? 20 : 5;
                  const delta: Record<string, Point> = {
                    ArrowLeft: [-shift, 0], ArrowRight: [shift, 0], ArrowUp: [0, -shift], ArrowDown: [0, shift],
                  };
                  if (!delta[event.key]) return;
                  event.preventDefault();
                  update(resizeBox(item, corner, ...delta[event.key], canvasHeight));
                }}>
                <span aria-hidden="true" className="size-3 rounded-[3px] border-2 border-accent bg-surface" />
              </button>);
            })}
          {board.items.length === 0 && !preview && (
            <p className="pointer-events-none absolute inset-x-4 top-1/2 -translate-y-1/2 text-center text-sm text-muted">Choose Text, Box, or Arrow to start.</p>
          )}
        </div>
        <p className="text-xs text-muted">Double-click the canvas to write, or double-click text or a box to edit. Drag a box corner to resize. Shift-click to select several.</p>
        <button className="sr-only focus:not-sr-only" type="button" onClick={() => addText([25, 25])}>Add text using keyboard</button>
      </div>
    </dialog>
  );
}
