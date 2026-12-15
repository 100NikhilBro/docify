"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { ArrowUpRight, Hand, MousePointer2, Pencil, Square, Trash2, Type, X } from "lucide-react";
import { Button } from "@/components/ui/button";

type Point = [number, number];
type Tool = "pan" | "select" | "text" | "box" | "arrow" | "pen";
type Item = {
  id: string;
  kind: Exclude<Tool, "select" | "pan">;
  color: string;
  start: Point;
  end: Point;
  points?: Point[];
  text?: string;
  source?: string;
  scale?: Point;
};
type Board = { items: Item[] };
type Capture = { text: string; source: string };
type Corner = "nw" | "ne" | "sw" | "se";
type Camera = { x: number; y: number; zoom: number };
type Frame = [number, number, number, number];
type Gesture = { pointer: number; anchor: Point; dragged: boolean } & (
  | { mode: "draw"; item: Item }
  | { mode: "move"; items: Item[] }
  | { mode: "resize"; items: Item[]; frame: Frame; corner: Corner }
  | { mode: "marquee"; previous: string[] }
  | { mode: "pan"; camera: Camera }
);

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
  { value: "pan", label: "Pan canvas", icon: Hand },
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

function bounds(item: Item): Frame {
  if (item.kind === "text") {
    const [x, y] = item.start;
    const [sx, sy] = item.scale ?? [1, 1];
    const lines = (item.text || "").split("\n").reduce((count, line) => count + Math.max(1, Math.ceil(line.length / 35)), 0);
    return [x, y, x + 310 * sx, y + (Math.min(4, lines) * 24 + 8) * sy];
  }
  return (item.points?.length ? item.points : [item.start, item.end]).reduce<Frame>(
    ([left, top, right, bottom], [x, y]) =>
      [Math.min(left, x), Math.min(top, y), Math.max(right, x), Math.max(bottom, y)],
    [Infinity, Infinity, -Infinity, -Infinity]);
}

function selectionFrame(items: Item[]): Frame {
  return items.map(bounds).reduce<Frame>(([l, t, r, b], [left, top, right, bottom]) =>
    [Math.min(l, left), Math.min(t, top), Math.max(r, right), Math.max(b, bottom)],
  [Infinity, Infinity, -Infinity, -Infinity]);
}

function resize(items: Item[], [left, top, right, bottom]: Frame, corner: Corner, dx: number, dy: number) {
  const west = corner.endsWith("w");
  const north = corner.startsWith("n");
  const x = west ? right : left;
  const y = north ? bottom : top;
  const width = right - left;
  const height = bottom - top;
  const sx = width ? Math.max(Math.min(12 / width, 1), 1 + (west ? -dx : dx) / width) : 1;
  const sy = height ? Math.max(Math.min(12 / height, 1), 1 + (north ? -dy : dy) / height) : 1;
  const transform = ([px, py]: Point): Point => [x + (px - x) * sx, y + (py - y) * sy];
  const group = items.length > 1 || items[0]?.kind === "text";
  return items.map((item) => {
    const [oldX, oldY] = item.scale ?? [1, 1];
    return { ...item, start: transform(item.start), end: transform(item.end), points: item.points?.map(transform),
      scale: group ? [oldX * sx, oldY * sy] as Point : item.scale };
  });
}

function zoomAt(camera: Camera, point: Point, factor: number): Camera {
  const zoom = Math.max(0.15, Math.min(4, camera.zoom * factor));
  const ratio = zoom / camera.zoom;
  return { zoom, x: point[0] - (point[0] - camera.x) * ratio, y: point[1] - (point[1] - camera.y) * ratio };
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
  const [preview, setPreview] = useState<Item[]>([]);
  const [marquee, setMarquee] = useState<Frame | null>(null);
  const [camera, setCamera] = useState<Camera>({ x: 0, y: 0, zoom: 1 });
  const viewport = useRef<HTMLDivElement>(null);
  const spaceHeld = useRef(false);
  const [saveError, setSaveError] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const editable = selectedIds.length === 1
    ? board.items.find((item) => item.id === selectedIds[0] && (item.kind === "box" || item.kind === "text"))
    : undefined;
  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
    const canvas = viewport.current;
    if (!canvas) return;
    const zoom = Math.min(1, canvas.clientWidth / 1000);
    const far = captured ?? initial.items[0];
    const [x, y] = far?.start ?? [0, 0];
    queueMicrotask(() => setCamera({
      x: x < 0 || x > 850 ? 35 - x * zoom : 0,
      y: y < 0 || y > canvas.clientHeight / zoom - 90 ? 35 - y * zoom : 0,
      zoom,
    }));
    function wheel(event: WheelEvent) {
      if (!canvas || (event.target as Element).closest("textarea")) return;
      event.preventDefault();
      if (gesture.current) return;
      const rect = canvas.getBoundingClientRect();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.clientHeight : 1;
      setCamera((current) => event.ctrlKey || event.metaKey
        ? zoomAt(current, [event.clientX - rect.left, event.clientY - rect.top], Math.exp(-event.deltaY * unit * 0.004))
        : { ...current, x: current.x - (event.shiftKey && !event.deltaX ? event.deltaY : event.deltaX) * unit,
          y: current.y - (event.shiftKey ? 0 : event.deltaY) * unit });
    }
    const releaseSpace = () => { spaceHeld.current = false; };
    window.addEventListener("blur", releaseSpace);
    canvas.addEventListener("wheel", wheel, { passive: false });
    return () => {
      window.removeEventListener("blur", releaseSpace);
      canvas.removeEventListener("wheel", wheel);
    };
  }, [captured, initial]);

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
    const item: Item = {
      id: crypto.randomUUID(), kind: "text", color,
      start, end: start, text: "",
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

  function screenPoint(event: Pick<PointerEvent<HTMLDivElement>, "currentTarget" | "clientX" | "clientY">): Point {
    const rect = event.currentTarget.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  }

  function world([x, y]: Point): Point {
    return [(x - camera.x) / camera.zoom, (y - camera.y) / camera.zoom];
  }

  function begin(event: PointerEvent<HTMLDivElement>) {
    const target = event.target as Element;
    if (gesture.current || target.closest("textarea") || (event.button !== 0 && event.button !== 1)) return;
    const screen = screenPoint(event);
    const start = world(screen);
    const base = { pointer: event.pointerId, anchor: start, dragged: false };
    if (tool === "pan" || spaceHeld.current || event.button === 1) {
      event.preventDefault();
      gesture.current = { ...base, mode: "pan", anchor: screen, camera, dragged: true };
    } else if (tool === "text") {
      addText(start);
      return;
    } else if (tool === "select") {
      const id = target.closest<HTMLElement | SVGElement>("[data-board-item]")?.dataset.boardItem;
      const existing = board.items.find((item) => item.id === id);
      const corner = target.closest<HTMLElement>("[data-resize]")?.dataset.resize as Corner | undefined;
      if (corner) {
        event.preventDefault();
        gesture.current = { ...base, mode: "resize", items: selection, frame: selectionFrame(selection), corner };
      } else if (existing) {
        if (event.shiftKey) {
          setSelectedIds((ids) => ids.includes(existing.id) ? ids.filter((key) => key !== existing.id) : [...ids, existing.id]);
          return;
        }
        const items = selectedIds.includes(existing.id) ? selection : [existing];
        setSelectedIds(items.map((item) => item.id));
        setColor(existing.color);
        gesture.current = { ...base, mode: "move", items };
        return;
      } else {
        if (!event.shiftKey) setSelectedIds([]);
        gesture.current = { ...base, mode: "marquee", previous: event.shiftKey ? selectedIds : [] };
        return;
      }
    } else {
      const item: Item = { id: crypto.randomUUID(), kind: tool, color, start, end: start, points: tool === "pen" ? [start] : undefined };
      gesture.current = { ...base, mode: "draw", item, dragged: true };
      setPreview([item]);
    }
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function transformItems(active: Exclude<Gesture, { mode: "marquee" | "pan" }>, end: Point): Item[] {
    const dx = end[0] - active.anchor[0];
    const dy = end[1] - active.anchor[1];
    if (active.mode === "resize") return resize(active.items, active.frame, active.corner, dx, dy);
    if (active.mode === "draw") {
      const points = active.item.points;
      return [{ ...active.item, end, points: points && points.length < 2000 ? [...points, end] : points }];
    }
    const shift = ([x, y]: Point): Point => [x + dx, y + dy];
    return active.items.map((item) => ({ ...item, start: shift(item.start), end: shift(item.end), points: item.points?.map(shift) }));
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const active = gesture.current;
    if (active?.pointer !== event.pointerId) return;
    const screen = screenPoint(event);
    if (active.mode === "pan") {
      setCamera({ ...active.camera, x: active.camera.x + screen[0] - active.anchor[0],
        y: active.camera.y + screen[1] - active.anchor[1] });
      return;
    }
    const end = world(screen);
    if (!active.dragged) {
      if (Math.hypot(end[0] - active.anchor[0], end[1] - active.anchor[1]) * camera.zoom < 4) return;
      active.dragged = true;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    if (active.mode === "marquee") {
      setMarquee([Math.min(end[0], active.anchor[0]), Math.min(end[1], active.anchor[1]),
        Math.max(end[0], active.anchor[0]), Math.max(end[1], active.anchor[1])]);
      return;
    }
    const items = transformItems(active, end);
    if (active.mode === "draw" && active.item.kind === "pen") active.item = items[0];
    setPreview(items);
  }

  function finish(event: PointerEvent<HTMLDivElement>, commit: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    gesture.current = null;
    setPreview([]);
    setMarquee(null);
    if (!commit || !active.dragged || active.mode === "pan") return;
    const end = world(screenPoint(event));
    if (active.mode === "marquee") {
      const [x, y] = active.anchor;
      const hits = board.items.filter((item) => {
        const [left, top, right, bottom] = bounds(item);
        return right >= Math.min(x, end[0]) && left <= Math.max(x, end[0])
          && bottom >= Math.min(y, end[1]) && top <= Math.max(y, end[1]);
      });
      setSelectedIds([...new Set([...active.previous, ...hits.map((item) => item.id)])]);
      return;
    }
    const items = transformItems(active, end);
    if (active.mode !== "draw") {
      replaceItems(items);
      return;
    }
    const [item] = items;
    const dx = Math.abs(item.end[0] - item.start[0]) * camera.zoom;
    const dy = Math.abs(item.end[1] - item.start[1]) * camera.zoom;
    if (item.kind === "box" && (dx < 8 || dy < 8)) return;
    if (item.kind !== "pen" && Math.hypot(dx, dy) < 8) return;
    save([...board.items, item]);
    setSelectedIds([item.id]);
    setTool("select");
  }

  function replaceItems(items: Item[]) {
    const updates = new Map(items.map((item) => [item.id, item]));
    save(board.items.map((item) => updates.get(item.id) ?? item));
  }

  function zoom(factor: number) {
    const canvas = viewport.current;
    if (canvas && !gesture.current) {
      setCamera((current) => zoomAt(current, [canvas.clientWidth / 2, canvas.clientHeight / 2], factor));
    }
  }

  function selectAll() {
    setTool("select");
    setSelectedIds(board.items.map((item) => item.id));
  }

  const selection = board.items.filter((item) => selectedIds.includes(item.id));
  const updates = new Map(preview.map((item) => [item.id, item]));
  const displayed = board.items.map((item) => updates.get(item.id) ?? item);
  if (preview.length === 1 && !board.items.some((item) => item.id === preview[0].id)) displayed.push(preview[0]);
  const frame = selection.length ? selectionFrame(selection.map((item) => updates.get(item.id) ?? item)) : null;
  const screenFrame = ([left, top, right, bottom]: Frame) => ({
    left: camera.x + left * camera.zoom, top: camera.y + top * camera.zoom,
    width: (right - left) * camera.zoom, height: (bottom - top) * camera.zoom,
  });

  return (
    <dialog ref={dialog} aria-labelledby="notes-board-title" onClose={onClose}
      onKeyDown={(event) => {
        if (event.target instanceof HTMLTextAreaElement) return;
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
          event.preventDefault();
          selectAll();
          return;
        }
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        if (event.code === "Space" && event.target === viewport.current) {
          event.preventDefault();
          spaceHeld.current = true;
          return;
        }
        if (event.key === "F2" && editable) { event.preventDefault(); editText(editable.id); return; }
        if (event.key === "Delete" || event.key === "Backspace") {
          if (selectedIds.length) { event.preventDefault(); removeSelection(); }
          return;
        }
        const shortcut: Record<string, Tool> = { v: "select", h: "pan", t: "text", r: "box", a: "arrow", p: "pen" };
        const next = shortcut[event.key.toLowerCase()];
        if (next) setTool(next);
      }}
      onKeyUp={(event) => { if (event.code === "Space") spaceHeld.current = false; }}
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
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" variant="outline" onClick={selectAll} disabled={!board.items.length}>Select all</Button>
          <Button type="button" size="sm" variant="outline" onClick={() => zoom(0.8)} aria-label="Zoom out">−</Button>
          <output className="min-w-10 text-center text-xs text-muted">{Math.round(camera.zoom * 100)}%</output>
          <Button type="button" size="sm" variant="outline" onClick={() => zoom(1.25)} aria-label="Zoom in">+</Button>
          <Button type="button" size="sm" variant="outline" onClick={() => {
            const canvas = viewport.current;
            if (!canvas || gesture.current) return;
            if (!board.items.length) {
              setCamera({ x: 0, y: 0, zoom: Math.min(1, canvas.clientWidth / 1000) });
              return;
            }
            const [left, top, right, bottom] = selectionFrame(board.items);
            const level = Math.max(0.15, Math.min(1, (canvas.clientWidth - 48) / Math.max(1, right - left),
              (canvas.clientHeight - 48) / Math.max(1, bottom - top)));
            setCamera({ zoom: level, x: canvas.clientWidth / 2 - (left + right) / 2 * level,
              y: canvas.clientHeight / 2 - (top + bottom) / 2 * level });
          }}>Fit board</Button>
        </div>
        <div ref={viewport} tabIndex={0} aria-label="Notes canvas"
          className={`notes-sketch relative h-[min(56dvh,35rem)] min-h-64 w-full touch-none overflow-hidden rounded-lg border border-border-subtle bg-surface-2 select-none ${tool === "pan" ? "cursor-grab" : tool === "select" ? "cursor-default" : "cursor-crosshair"}`}
          style={{ backgroundPosition: `${camera.x}px ${camera.y}px`, backgroundSize: `${22 * camera.zoom}px ${22 * camera.zoom}px` }}
          onPointerDown={begin}
          onDoubleClick={(event) => {
            const target = event.target as Element;
            if (tool !== "select" || target.closest("textarea, [data-resize]")) return;
            const id = target.closest("[data-board-item]")?.getAttribute("data-board-item");
            const item = board.items.find((entry) => entry.id === id);
            if (item?.kind === "text" || item?.kind === "box") editText(item.id);
            if (!item) addText(world(screenPoint(event)));
          }}
          onPointerMove={move}
          onDragStart={(event) => event.preventDefault()}
          onPointerUp={(event) => finish(event, true)}
          onPointerLeave={(event) => {
            if (!event.currentTarget.hasPointerCapture(event.pointerId)) finish(event, false);
          }}
          onPointerCancel={(event) => finish(event, false)}
          onLostPointerCapture={(event) => finish(event, false)}>
          <div className="absolute left-0 top-0 size-full origin-top-left"
            style={{ transform: `translate(${camera.x}px, ${camera.y}px) scale(${camera.zoom})` }}>
          <svg className="absolute left-0 top-0 size-full overflow-visible">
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
              </g>
            ))}
          </svg>
          {displayed.filter((item) => item.kind === "text" || item.kind === "box").map((item) => {
            const box = item.kind === "box";
            const [left, top, right, bottom] = bounds(item);
            const [sx, sy] = item.scale ?? [1, 1];
            const style = {
              left, top, width: box ? right - left : 310 * sx,
              height: box ? bottom - top : undefined,
              fontSize: 18 * sy, lineHeight: 1.25,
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
                className={`absolute z-20 resize-none select-text rounded border border-accent bg-surface p-1 text-base leading-snug outline-none sm:text-sm ${box ? "text-center" : ""}`} />;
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
          </div>
          {marquee && <div aria-hidden="true" className="pointer-events-none absolute border border-accent bg-accent/10" style={screenFrame(marquee)} />}
          {tool === "select" && frame && !editingId && !marquee && (
            <>
              <div aria-hidden="true" className="pointer-events-none absolute border border-dashed border-accent"
                style={{ ...screenFrame(frame), transform: "translate(-4px, -4px)", padding: 4, boxSizing: "content-box" }} />
              {(selection.length > 1 || selection[0]?.kind === "box") && corners.map((corner) => {
                const { left, top, width, height } = screenFrame(frame);
                return <button key={corner} type="button" data-resize={corner}
                  aria-label={`Resize selection from ${corner === "nw" ? "top left" : corner === "ne" ? "top right" : corner === "sw" ? "bottom left" : "bottom right"}`}
                  className="absolute z-10 grid size-7 -translate-x-1/2 -translate-y-1/2 place-items-center rounded focus-visible:outline-2 focus-visible:outline-accent"
                  style={{ left: left + (corner.endsWith("e") ? width : 0), top: top + (corner.startsWith("s") ? height : 0), cursor: `${corner}-resize` }}
                  onKeyDown={(event) => {
                    const shift = (event.shiftKey ? 20 : 5) / camera.zoom;
                    const delta: Record<string, Point> = {
                      ArrowLeft: [-shift, 0], ArrowRight: [shift, 0], ArrowUp: [0, -shift], ArrowDown: [0, shift],
                    };
                    if (!delta[event.key]) return;
                    event.preventDefault();
                    replaceItems(resize(selection, frame, corner, ...delta[event.key]));
                  }}>
                  <span aria-hidden="true" className="size-3 rounded-[3px] border-2 border-accent bg-surface" />
                </button>;
              })}
            </>
          )}
          {board.items.length === 0 && !preview.length && (
            <p className="pointer-events-none absolute inset-x-4 top-1/2 -translate-y-1/2 text-center text-sm text-muted">Choose Text, Box, or Arrow to start.</p>
          )}
        </div>
        <p className="text-xs text-muted">Drag from empty space to select items, then move, resize, or delete them together. Scroll or use Pan to move around. Ctrl/⌘ + scroll zooms.</p>
        <button className="sr-only focus:not-sr-only" type="button" onClick={() => addText(world([25, 25]))}>Add text using keyboard</button>
      </div>
    </dialog>
  );
}
