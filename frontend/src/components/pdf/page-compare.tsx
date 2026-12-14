"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { ChevronDown, ChevronUp, Diff, SplitSquareHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";
import type { ZoomState } from "./pdf-viewer";

export type CompareMode = "slider" | "diff";

interface Rendered {
  before: HTMLCanvasElement | null;
  after: HTMLCanvasElement | null;
  ratio: number;
  scale: number;
}
type Area = { left: number; top: number; width: number; height: number; kind: "added" | "removed" | "both" };

/** Renders one page of a document to an offscreen canvas at the given scale. */
async function renderPage(pdf: PDFDocumentProxy | null, page: number, scale: number, ratio: number) {
  if (!pdf || page >= pdf.numPages) return null;
  const p = await pdf.getPage(page + 1);
  const vp = p.getViewport({ scale: scale * ratio });
  const canvas = document.createElement("canvas");
  canvas.width = Math.floor(vp.width);
  canvas.height = Math.floor(vp.height);
  await p.render({ canvas, viewport: vp }).promise;
  return canvas;
}

async function pageWidth(pdf: PDFDocumentProxy | null, page: number) {
  if (!pdf || page >= pdf.numPages) return 0;
  return (await pdf.getPage(page + 1)).getViewport({ scale: 1 }).width;
}

/**
 * Before/after on one page: an overlay with a slider to wipe between the two,
 * or a differences view that greys out what is the same and colours what changed
 * (green: added, red: removed), with a box around each changed area.
 */
export function PageCompare({
  before,
  after,
  page,
  mode,
  onModeChange,
  zoom,
  onViewInfo,
  beforeLabel = "Before",
  afterLabel = "After",
  className,
  minHeight = 520,
  hideModeSwitch,
}: {
  before: PDFDocumentProxy | null;
  after: PDFDocumentProxy | null;
  page: number;
  mode: CompareMode;
  onModeChange: (m: CompareMode) => void;
  zoom?: ZoomState;
  onViewInfo?: (info: { numPages: number; scale: number }) => void;
  beforeLabel?: string;
  afterLabel?: string;
  className?: string;
  minHeight?: number;
  /** the page around it already offers the mode choice */
  hideModeSwitch?: boolean;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const beforeRef = useRef<HTMLCanvasElement>(null);
  const afterRef = useRef<HTMLCanvasElement>(null);
  const diffRef = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  const [rendered, setRendered] = useState<Rendered | null>(null);
  const [busy, setBusy] = useState(false);
  const [pos, setPos] = useState(50);
  const [areas, setAreas] = useState<Area[]>([]);
  const [current, setCurrent] = useState(-1);
  const dragging = useRef(false);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // render both pages at the same scale
  useEffect(() => {
    if (!width || (!before && !after)) return;
    let cancelled = false;
    setBusy(true);
    (async () => {
      try {
        const w = Math.max(await pageWidth(before, page), await pageWidth(after, page)) || 595;
        const scale = zoom && zoom.mode === "custom" ? zoom.scale : Math.max(0.2, (width - 32) / w);
        const ratio = Math.min(2, window.devicePixelRatio || 1);
        const [b, a] = await Promise.all([renderPage(before, page, scale, ratio), renderPage(after, page, scale, ratio)]);
        if (!cancelled) {
          setRendered({ before: b, after: a, ratio, scale });
          onViewInfo?.({ numPages: Math.max(before?.numPages ?? 0, after?.numPages ?? 0), scale });
        }
      } catch {
        /* a document was replaced while rendering; the next render follows */
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [before, after, page, width, zoom?.mode, zoom?.scale]);

  const size = useMemo(() => {
    if (!rendered) return null;
    const w = Math.max(rendered.before?.width ?? 0, rendered.after?.width ?? 0);
    const h = Math.max(rendered.before?.height ?? 0, rendered.after?.height ?? 0);
    return { w, h, cssW: w / rendered.ratio, cssH: h / rendered.ratio };
  }, [rendered]);

  // paint the current mode
  useEffect(() => {
    if (!rendered || !size) return;
    const paint = (target: HTMLCanvasElement | null, src: HTMLCanvasElement | null) => {
      if (!target) return;
      target.width = size.w;
      target.height = size.h;
      const ctx = target.getContext("2d")!;
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, size.w, size.h);
      if (src) ctx.drawImage(src, 0, 0);
    };
    if (mode === "slider") {
      paint(beforeRef.current, rendered.before);
      paint(afterRef.current, rendered.after);
      return;
    }
    const target = diffRef.current;
    if (!target) return;
    const a = document.createElement("canvas");
    const b = document.createElement("canvas");
    paint(a, rendered.before);
    paint(b, rendered.after);
    const da = a.getContext("2d")!.getImageData(0, 0, size.w, size.h).data;
    const db = b.getContext("2d")!.getImageData(0, 0, size.w, size.h).data;
    target.width = size.w;
    target.height = size.h;
    const ctx = target.getContext("2d")!;
    const out = ctx.createImageData(size.w, size.h);
    const o = out.data;
    const cell = Math.max(6, Math.round(10 * rendered.ratio));
    const cols = Math.ceil(size.w / cell), rows = Math.ceil(size.h / cell);
    const grid = new Uint8Array(cols * rows); // 1 added, 2 removed, 3 both
    for (let i = 0, px = 0; i < da.length; i += 4, px++) {
      const d = Math.max(Math.abs(da[i] - db[i]), Math.abs(da[i + 1] - db[i + 1]), Math.abs(da[i + 2] - db[i + 2]));
      const la = (da[i] * 299 + da[i + 1] * 587 + da[i + 2] * 114) / 1000;
      const lb = (db[i] * 299 + db[i + 1] * 587 + db[i + 2] * 114) / 1000;
      if (d > 48) {
        const added = lb < la;
        o[i] = added ? 22 : 220;
        o[i + 1] = added ? 163 : 38;
        o[i + 2] = added ? 74 : 38;
        o[i + 3] = 255;
        const x = px % size.w, y = (px / size.w) | 0;
        grid[((y / cell) | 0) * cols + ((x / cell) | 0)] |= added ? 1 : 2;
      } else {
        const v = 255 - (255 - lb) * 0.22;
        o[i] = o[i + 1] = o[i + 2] = v;
        o[i + 3] = 255;
      }
    }
    ctx.putImageData(out, 0, 0);
    // group neighbouring changed cells (with a one-cell gap) into areas
    const seen = new Uint8Array(cols * rows);
    const found: Area[] = [];
    for (let start = 0; start < grid.length; start++) {
      if (!grid[start] || seen[start]) continue;
      let x0 = cols, y0 = rows, x1 = 0, y1 = 0, kinds = 0;
      const stack = [start];
      seen[start] = 1;
      while (stack.length) {
        const c = stack.pop()!;
        const cx = c % cols, cy = (c / cols) | 0;
        kinds |= grid[c];
        x0 = Math.min(x0, cx); y0 = Math.min(y0, cy); x1 = Math.max(x1, cx); y1 = Math.max(y1, cy);
        for (let dy = -2; dy <= 2; dy++)
          for (let dx = -3; dx <= 3; dx++) {
            const nx = cx + dx, ny = cy + dy;
            if (nx < 0 || ny < 0 || nx >= cols || ny >= rows) continue;
            const n = ny * cols + nx;
            if (grid[n] && !seen[n]) {
              seen[n] = 1;
              stack.push(n);
            }
          }
      }
      const r = rendered.ratio, pad = 4;
      found.push({
        left: (x0 * cell) / r - pad, top: (y0 * cell) / r - pad,
        width: ((x1 - x0 + 1) * cell) / r + pad * 2, height: ((y1 - y0 + 1) * cell) / r + pad * 2,
        kind: kinds === 1 ? "added" : kinds === 2 ? "removed" : "both",
      });
    }
    found.sort((p, q) => p.top - q.top || p.left - q.left);
    setAreas(found);
    setCurrent(-1);
  }, [rendered, size, mode]);

  const go = (step: number) => {
    if (!areas.length) return;
    const next = (current + step + areas.length) % areas.length;
    setCurrent(next);
    scrollRef.current?.querySelector<HTMLElement>(`[data-area="${next}"]`)?.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
  };
  const fromPointer = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    setPos(Math.max(0, Math.min(100, ((e.clientX - r.left) / r.width) * 100)));
  };
  const missing = rendered && (!rendered.before || !rendered.after);

  return (
    <div className={cn("flex min-w-0 flex-col overflow-hidden rounded-2xl border bg-card", className)}>
      <div className="flex h-10 items-center gap-2 border-b px-2">
        <div className={cn("inline-flex rounded-lg bg-muted p-0.5", hideModeSwitch && "hidden")} role="tablist" aria-label="Compare mode">
          {([["slider", "Overlay", SplitSquareHorizontal], ["diff", "Differences", Diff]] as const).map(([m, label, Icon]) => (
            <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => onModeChange(m)}
              className={cn("inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors", mode === m && "bg-card text-foreground shadow-sm")}>
              <Icon className="h-3.5 w-3.5" /> {label}
            </button>
          ))}
        </div>
        <div className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
          {mode === "slider" ? <span className="max-sm:hidden">Drag the handle to wipe between {beforeLabel.toLowerCase()} and {afterLabel.toLowerCase()}.</span> : rendered && !busy && (
            areas.length ? (
              <span><b className="text-foreground">{areas.length}</b> changed {areas.length === 1 ? "area" : "areas"} on this page<span className="max-sm:hidden">: <span className="text-emerald-600">green</span> added, <span className="text-red-600">red</span> removed</span></span>
            ) : "No visible differences on this page"
          )}
        </div>
        {mode === "diff" && areas.length > 0 && (
          <div className="flex shrink-0">
            <Button variant="ghost" size="icon-sm" onClick={() => go(-1)} aria-label="Previous difference" title="Previous difference"><ChevronUp /></Button>
            <Button variant="ghost" size="icon-sm" onClick={() => go(1)} aria-label="Next difference" title="Next difference"><ChevronDown /></Button>
          </div>
        )}
      </div>
      <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-auto [scrollbar-gutter:stable] bg-[color-mix(in_oklab,var(--muted)_70%,var(--background))]" style={{ minHeight: `min(${minHeight}px, 72dvh)` }}>
        {(busy || !rendered) && <div className="absolute inset-0 z-10 flex items-center justify-center bg-muted/30"><Spinner className="h-6 w-6" /></div>}
        {missing && <div className="mx-4 mt-3 rounded-lg border bg-card px-3 py-2 text-xs text-muted-foreground">Page {page + 1} only exists in the {rendered!.before ? beforeLabel.toLowerCase() : afterLabel.toLowerCase()} version.</div>}
        {size && (
          <div className="flex min-h-full items-start justify-center p-4">
            <div className="relative bg-white shadow-md" style={{ width: size.cssW, height: size.cssH }}>
              {mode === "slider" ? (
                <div
                  className="absolute inset-0 cursor-ew-resize touch-none select-none"
                  onPointerDown={(e) => { dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId); fromPointer(e); }}
                  onPointerMove={(e) => dragging.current && fromPointer(e)}
                  onPointerUp={() => (dragging.current = false)}
                  onPointerCancel={() => (dragging.current = false)}
                >
                  <canvas ref={beforeRef} className="absolute inset-0 h-full w-full" />
                  <canvas ref={afterRef} className="absolute inset-0 h-full w-full" style={{ clipPath: `inset(0 0 0 ${pos}%)` }} />
                  <span className="pointer-events-none absolute left-2 top-2 rounded-md bg-zinc-900/75 px-1.5 py-0.5 text-[11px] font-medium text-white" style={{ opacity: pos > 12 ? 1 : 0 }}>{beforeLabel}</span>
                  <span className="pointer-events-none absolute right-2 top-2 rounded-md bg-highlight px-1.5 py-0.5 text-[11px] font-medium text-highlight-foreground" style={{ opacity: pos < 88 ? 1 : 0 }}>{afterLabel}</span>
                  <div className="pointer-events-none absolute inset-y-0 w-0.5 -translate-x-1/2 bg-primary shadow-[0_0_0_1px_rgba(255,255,255,0.8)]" style={{ left: `${pos}%` }} />
                  <div
                    role="slider"
                    tabIndex={0}
                    aria-label={`Wipe between ${beforeLabel} and ${afterLabel}`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(pos)}
                    onKeyDown={(e) => {
                      if (e.key === "ArrowLeft") setPos((p) => Math.max(0, p - 5));
                      else if (e.key === "ArrowRight") setPos((p) => Math.min(100, p + 5));
                      else return;
                      e.preventDefault();
                    }}
                    className="flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 border-white bg-primary text-primary-foreground shadow-lg outline-none focus-visible:ring-4 focus-visible:ring-primary/40"
                    style={{ position: "absolute", left: `${pos}%`, top: "50%" }}
                  >
                    <SplitSquareHorizontal className="h-4 w-4" />
                  </div>
                </div>
              ) : (
                <>
                  <canvas ref={diffRef} className="absolute inset-0 h-full w-full" />
                  {areas.map((a, i) => (
                    <div
                      key={i}
                      data-area={i}
                      className={cn(
                        "pointer-events-none absolute rounded-[3px] border-2 transition-shadow",
                        a.kind === "added" ? "border-emerald-500" : a.kind === "removed" ? "border-red-500" : "border-amber-500",
                        i === current && "ring-4 ring-primary/40",
                      )}
                      style={{ left: a.left, top: a.top, width: a.width, height: a.height }}
                    />
                  ))}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
