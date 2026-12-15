"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Bold, Check, Eraser, Italic, MoreHorizontal, RotateCcw, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import type { FontFamily, StyleOverride } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { OverlayContext } from "@/components/pdf/pdf-viewer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

// ---------------------------------------------------------------- helpers

export const intToHex = (n: number | undefined) => `#${((n ?? 0) & 0xffffff).toString(16).padStart(6, "0")}`;
export const hexToInt = (hex: string) => parseInt(hex.replace("#", ""), 16) || 0;

let fontsPromise: Promise<FontFamily[]> | null = null;
export function useFonts(): FontFamily[] {
  const [fonts, setFonts] = useState<FontFamily[]>([]);
  useEffect(() => {
    fontsPromise ??= api.get<FontFamily[]>("/fonts").catch(() => {
      fontsPromise = null;
      return [];
    });
    fontsPromise.then(setFonts);
  }, []);
  return fonts;
}

/** Read an image file and shrink it so its long side is at most `max` pixels. */
export async function downscaleImage(file: File, max = 1600): Promise<{ dataUrl: string; width: number; height: number }> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, w, h);
  const jpeg = file.type === "image/jpeg";
  return { dataUrl: canvas.toDataURL(jpeg ? "image/jpeg" : "image/png", 0.9), width: w, height: h };
}

// ---------------------------------------------------------------- style controls

export function StyleControls({
  value,
  onChange,
  fallbackFont,
  compact,
  onReset,
}: {
  value: StyleOverride;
  onChange: (patch: StyleOverride) => void;
  /** shown in the font list when no font is chosen (the original font) */
  fallbackFont?: string;
  compact?: boolean;
  onReset?: () => void;
}) {
  const fonts = useFonts();
  const [size, setSize] = useState(value.size ? String(value.size) : "");
  useEffect(() => setSize(value.size ? String(value.size) : ""), [value.size]);
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", compact && "gap-1")}>
      <select
        aria-label="Font"
        className={cn("h-8 min-w-0 rounded-lg border bg-background px-2 text-xs", compact ? "w-32" : "min-w-[9rem] flex-1")}
        value={value.font ?? ""}
        onChange={(e) => onChange({ font: e.target.value || undefined })}
      >
        <option value="">{fallbackFont ? `Original (${fallbackFont})` : "Original font"}</option>
        {fonts.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
      </select>
      <input
        aria-label="Font size"
        type="number"
        min={3}
        max={96}
        step={0.5}
        placeholder="Size"
        className="h-8 w-16 rounded-lg border bg-background px-2 text-xs"
        value={size}
        onChange={(e) => setSize(e.target.value)}
        onBlur={() => Number(size || 0) !== (value.size ?? 0) && onChange({ size: Number(size) || undefined })}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      />
      <Button type="button" size="icon-sm" variant={value.bold ? "secondary" : "ghost"} aria-pressed={!!value.bold} aria-label="Bold" title="Bold" onClick={() => onChange({ bold: !value.bold })}><Bold /></Button>
      <Button type="button" size="icon-sm" variant={value.italic ? "secondary" : "ghost"} aria-pressed={!!value.italic} aria-label="Italic" title="Italic" onClick={() => onChange({ italic: !value.italic })}><Italic /></Button>
      <label className="relative flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border" title="Text colour">
        <span className="h-4 w-4 rounded-full border" style={{ background: intToHex(value.color) }} />
        <input type="color" aria-label="Text colour" className="absolute inset-0 cursor-pointer opacity-0" value={intToHex(value.color)} onChange={(e) => onChange({ color: hexToInt(e.target.value) })} />
      </label>
      {onReset && <Button type="button" size="icon-sm" variant="ghost" aria-label="Reset style" title="Back to the original style" onClick={onReset}><RotateCcw /></Button>}
    </div>
  );
}

// ---------------------------------------------------------------- inline editor

export function InlineEditor({
  ctx,
  rect,
  initial,
  placeholder,
  multiline,
  busy,
  onSubmit,
  onCancel,
  onDelete,
  onMore,
  submitLabel = "Save",
  toolbar,
  fontColor,
  fontSize,
}: {
  ctx: OverlayContext;
  rect: number[];
  initial: string;
  placeholder?: string;
  multiline?: boolean;
  busy?: boolean;
  onSubmit: (text: string) => void;
  onCancel: () => void;
  onDelete?: () => void;
  onMore?: () => void;
  submitLabel?: string;
  toolbar?: React.ReactNode;
  fontColor?: string;
  /** the text size on the page (points); by default the box's height decides */
  fontSize?: number;
}) {
  const [text, setText] = useState(initial);
  const ref = useRef<HTMLTextAreaElement & HTMLInputElement>(null);
  useEffect(() => {
    setText(initial);
    requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.select();
    });
  }, [initial, rect]);
  const pos = ctx.toViewport(rect);
  if (!pos) return null;
  const scale = pos.height / Math.max(1, rect[3] - rect[1]);
  const fontPx = fontSize ? Math.max(14, Math.min(22, fontSize * scale * 1.15)) : Math.max(11, Math.min(28, pos.height * 0.78));
  const rows = Math.max(1, text.split("\n").length);
  const keyDown = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "Escape") onCancel();
    if (e.key === "Enter" && (!multiline || !e.shiftKey)) {
      e.preventDefault();
      onSubmit(text);
    }
  };
  const common = {
    value: text,
    placeholder,
    onKeyDown: keyDown,
    disabled: busy,
    "aria-label": "New text",
    className: "block w-full resize-none rounded-md border-2 border-primary bg-white px-1.5 py-0.5 leading-tight text-black shadow-lg outline-none",
    style: { fontSize: fontPx, color: fontColor },
  };
  return (
    <div
      className="absolute z-30"
      style={{ left: Math.max(0, pos.left - 6), top: Math.max(0, pos.top - 5), minWidth: Math.max(pos.width + 12, 200) }}
      onPointerDown={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
    >
      {multiline ? (
        <textarea ref={ref} rows={rows} {...common} onChange={(e) => setText(e.target.value)} />
      ) : (
        <input ref={ref} {...common} onChange={(e) => setText(e.target.value)} />
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-1 rounded-xl border bg-card p-1 shadow-lg">
        <Button size="sm" className="md:h-7 md:px-2.5" loading={busy} onClick={() => onSubmit(text)}><Check /> {submitLabel}</Button>
        {onDelete && <Button size="sm" variant="ghost" className="md:h-7 md:px-2" onClick={onDelete} title="Remove this text from the page"><Eraser /> Delete</Button>}
        {toolbar}
        <div className="flex-1" />
        {onMore && <Button size="icon-sm" variant="ghost" onClick={onMore} aria-label="More options" title="More options in the side panel"><MoreHorizontal /></Button>}
        <Button size="icon-sm" variant="ghost" onClick={onCancel} aria-label="Cancel" title="Cancel (Esc)"><X /></Button>
      </div>
      <div className="mt-1 inline-block rounded-md bg-card/95 px-1.5 py-0.5 text-[10px] text-muted-foreground shadow-sm">{multiline ? "Enter to save, Shift+Enter for a new line" : "Enter to save"}, Esc to cancel</div>
    </div>
  );
}

// ---------------------------------------------------------------- move bar

/** Arrow buttons shown on the page under the selected change, to move it. */
export function MoveBar({ ctx, rect, label, parts, busy, onMove, onClose }: {
  ctx: OverlayContext;
  rect: number[];
  label: string;
  /** what can be moved: the whole change, and for an added line each of its parts */
  parts: { key: string | null; label: string; dx: number; dy: number }[];
  busy?: boolean;
  onMove: (dx: number, dy: number, part?: string) => void;
  onClose: () => void;
}) {
  const [step, setStep] = useState(1);
  const [partKey, setPartKey] = useState<string | null>(null);
  const pos = ctx.toViewport(rect);
  if (!pos || !parts.length) return null;
  const part = parts.find((p) => p.key === partKey) ?? parts[0];
  const { dx, dy } = part;
  const move = (x: number, y: number) => onMove(x, y, part.key ?? undefined);
  const clamp = (v: number) => Math.max(-200, Math.min(200, Math.round(v * 10) / 10));
  const nudge = (x: number, y: number) => move(clamp(dx + x * step), clamp(dy + y * step));
  const arrows: [string, typeof ArrowUp, number, number][] = [
    ["Move left", ArrowLeft, -1, 0], ["Move up", ArrowUp, 0, -1], ["Move down", ArrowDown, 0, 1], ["Move right", ArrowRight, 1, 0],
  ];
  return (
    <div
      className="absolute z-30 flex max-w-[calc(100%-8px)] flex-wrap items-center gap-1 rounded-xl border bg-card p-1 shadow-lg max-sm:left-1!"
      style={{ left: Math.max(4, pos.left), top: pos.top + pos.height + 6 }}
      onPointerDown={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
      role="toolbar"
      aria-label={label}
    >
      {parts.length > 1 ? (
        <select aria-label="What to move" className="h-8 max-w-32 rounded-md border bg-background px-1.5 text-xs max-md:h-10 max-sm:w-full max-sm:max-w-none" value={part.key ?? ""}
          onChange={(e) => setPartKey(e.target.value || null)}>
          {parts.map((p) => <option key={p.key ?? ""} value={p.key ?? ""}>{p.label}</option>)}
        </select>
      ) : <span className="px-1.5 text-xs font-medium max-sm:hidden">{label}</span>}
      {arrows.map(([name, Icon, x, y]) => (
        <Button key={name} size="icon-sm" variant="outline" className="shrink-0 max-md:size-10" aria-label={name} title={name} disabled={busy} onClick={() => nudge(x, y)}><Icon /></Button>
      ))}
      <button type="button" className="shrink-0 whitespace-nowrap rounded-md border px-2 py-1 text-xs tabular-nums max-md:py-2" onClick={() => setStep((s) => (s === 1 ? 5 : 1))} title="Step size">{step} pt</button>
      {(dx !== 0 || dy !== 0) && <Button size="icon-sm" variant="ghost" className="max-md:size-10" aria-label="Back to the original place" title="Back to the original place" disabled={busy} onClick={() => move(0, 0)}><RotateCcw /></Button>}
      <Button size="icon-sm" variant="ghost" className="max-md:size-10" aria-label="Close" title="Close" onClick={onClose}><X /></Button>
    </div>
  );
}

// ---------------------------------------------------------------- signature pad

export function SignatureDialog({ open, onOpenChange, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; onDone: (dataUrl: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const [empty, setEmpty] = useState(true);
  const [ink, setInk] = useState("#111827");

  useEffect(() => {
    if (!open) return;
    setEmpty(true);
    requestAnimationFrame(() => {
      const c = canvasRef.current;
      if (!c) return;
      const ratio = window.devicePixelRatio || 1;
      c.width = c.clientWidth * ratio;
      c.height = c.clientHeight * ratio;
      const g = c.getContext("2d")!;
      g.scale(ratio, ratio);
      g.lineCap = "round";
      g.lineJoin = "round";
    });
  }, [open]);

  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as const;
  };
  const clear = () => {
    const c = canvasRef.current!;
    c.getContext("2d")!.clearRect(0, 0, c.width, c.height);
    setEmpty(true);
  };
  const finish = () => {
    // crop to the drawn strokes so the signature fills the box it is placed in
    const c = canvasRef.current!;
    const g = c.getContext("2d")!;
    const { data, width, height } = g.getImageData(0, 0, c.width, c.height);
    let x0 = width, y0 = height, x1 = 0, y1 = 0;
    for (let y = 0; y < height; y++)
      for (let x = 0; x < width; x++)
        if (data[(y * width + x) * 4 + 3] > 10) {
          x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
        }
    if (x1 <= x0 || y1 <= y0) return;
    const pad = 8;
    const out = document.createElement("canvas");
    out.width = x1 - x0 + pad * 2;
    out.height = y1 - y0 + pad * 2;
    out.getContext("2d")!.drawImage(c, x0 - pad, y0 - pad, out.width, out.height, 0, 0, out.width, out.height);
    onDone(out.toDataURL("image/png"));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Draw a signature</DialogTitle>
          <DialogDescription>Sign with your mouse, finger or pen. Then drag a box on the page where it should go.</DialogDescription>
        </DialogHeader>
        <canvas
          ref={canvasRef}
          className="h-48 w-full touch-none rounded-xl border-2 border-dashed bg-white"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drawing.current = true;
            const g = e.currentTarget.getContext("2d")!;
            const [x, y] = point(e);
            g.strokeStyle = ink;
            g.lineWidth = 2.4;
            g.beginPath();
            g.moveTo(x, y);
          }}
          onPointerMove={(e) => {
            if (!drawing.current) return;
            const g = e.currentTarget.getContext("2d")!;
            const [x, y] = point(e);
            g.lineTo(x, y);
            g.stroke();
            setEmpty(false);
          }}
          onPointerUp={() => (drawing.current = false)}
          onPointerCancel={() => (drawing.current = false)}
        />
        <div className="flex items-center gap-2 text-sm">
          Ink
          {["#111827", "#1d3fbf"].map((c) => (
            <button key={c} type="button" aria-label={c === "#111827" ? "Black ink" : "Blue ink"} onClick={() => setInk(c)}
              className={cn("h-6 w-6 rounded-full border-2", ink === c ? "border-primary" : "border-transparent")} style={{ background: c }} />
          ))}
          <div className="flex-1" />
          <Button variant="ghost" size="sm" onClick={clear}><Trash2 /> Clear</Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={empty} onClick={finish}>Place signature</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ---------------------------------------------------------------- shortcuts help

export const SHORTCUTS: [string, string][] = [
  ["Ctrl Z", "Undo"],
  ["Ctrl Shift Z  or  Ctrl Y", "Redo"],
  ["J  /  K", "Next / previous change"],
  ["A", "Approve the selected change"],
  ["R", "Reject the selected change"],
  ["E  or  Enter", "Edit the selected change on the page"],
  ["Delete", "Remove the selected change"],
  ["T", "Add text"],
  ["S", "Select an area"],
  ["W", "White-out an area"],
  ["Esc", "Cancel / clear the selection"],
  ["?", "Show these shortcuts"],
];

export function ShortcutsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>Shortcuts work when you are not typing in a text box. On a Mac use ⌘ instead of Ctrl.</DialogDescription>
        </DialogHeader>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
          {SHORTCUTS.map(([k, d]) => (
            <div key={k} className="contents">
              <dt className="flex flex-wrap gap-1">{k.split("  ").map((part, i) => part === "or" || part === "/" ? <span key={i} className="text-muted-foreground">{part}</span> : <span key={i} className="flex gap-1">{part.split(" ").map((x) => <kbd key={x} className="rounded-md border bg-muted px-1.5 py-0.5 font-mono text-xs">{x}</kbd>)}</span>)}</dt>
              <dd className="text-muted-foreground">{d}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
