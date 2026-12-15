"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy, PageViewport, RenderTask } from "pdfjs-dist";
import { ChevronLeft, ChevronRight, Expand, Maximize, Minimize, MoveHorizontal, ZoomIn, ZoomOut, Crop } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner, Tooltip } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export type ZoomMode = "fit-width" | "fit-page" | "custom";
export interface ZoomState {
  mode: ZoomMode;
  scale: number;
}

export interface Highlight {
  id: string;
  page: number;
  rect: number[]; // PDF points, top-left origin (PyMuPDF coordinates)
  tone?: "pending" | "approved" | "rejected" | "info" | "field" | "flagged" | "form";
  label?: string;
  active?: boolean;
}

const TONES: Record<NonNullable<Highlight["tone"]>, string> = {
  pending: "border-amber-500 bg-amber-400/20",
  flagged: "border-red-500 bg-red-500/15",
  approved: "border-emerald-600 bg-emerald-500/20",
  rejected: "border-zinc-400 bg-zinc-400/10 border-dashed",
  info: "border-blue-500 bg-blue-500/10",
  field: "border-sky-500/70 bg-sky-400/10 hover:bg-sky-400/25",
  form: "border-violet-500/80 border-dashed bg-violet-400/10 hover:bg-violet-400/30",
};

type PdfJs = typeof import("pdfjs-dist");
let pdfjsPromise: Promise<PdfJs> | null = null;
export function loadPdfJs(): Promise<PdfJs> {
  if (!pdfjsPromise) {
    pdfjsPromise = import("pdfjs-dist").then((mod) => {
      mod.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
      return mod;
    });
  }
  return pdfjsPromise;
}

export interface PdfViewerProps {
  /** API path relative to /api, e.g. /documents/{id}/file */
  src: string | null;
  reloadKey?: string | number;
  title?: React.ReactNode;
  highlights?: Highlight[];
  onHighlightClick?: (id: string) => void;
  selectable?: boolean;
  onSelectArea?: (page: number, rect: number[]) => void;
  page?: number;
  onPageChange?: (page: number) => void;
  zoom?: ZoomState;
  onZoomChange?: (zoom: ZoomState) => void;
  onLoaded?: (numPages: number) => void;
  toolbarExtra?: React.ReactNode;
  className?: string;
  minHeight?: number;
  /** Narrow pane: icon-only buttons, fewer controls. */
  compact?: boolean;
  /** A slim strip under the toolbar, e.g. a hint about what this pane shows. */
  notice?: React.ReactNode;
  /** Show only the title bar; page, zoom and selection are driven from outside. */
  hideToolbar?: boolean;
  /** Controlled "select area" mode. */
  selecting?: boolean;
  onSelectingChange?: (selecting: boolean) => void;
  /** Reports the page count and the rendered scale (for an external toolbar). */
  onViewInfo?: (info: { numPages: number; scale: number }) => void;
  /** Right side of the title bar when the toolbar is hidden. */
  titleExtra?: React.ReactNode;
  /** In selection mode, a click without dragging picks a point (PDF points, top-left origin). */
  onPickPoint?: (page: number, x: number, y: number) => void;
  /** Instruction shown while selecting. */
  selectHint?: React.ReactNode;
  /** Text lines that can be clicked to edit them (drawn under the highlights, visible on hover). */
  textTargets?: { id: string; page: number; rect: number[] }[];
  onTextTargetClick?: (id: string) => void;
  /** Extra content positioned on the page, e.g. an inline editor. */
  renderOverlay?: (ctx: OverlayContext) => React.ReactNode;
  /** The loaded document (for thumbnails or a compare view that reuse it). */
  onDocument?: (pdf: PDFDocumentProxy | null) => void;
}

export interface OverlayContext {
  page: number;
  scale: number;
  toViewport: (rect: number[]) => { left: number; top: number; width: number; height: number } | null;
}

export function PdfViewer({
  src,
  reloadKey,
  title,
  highlights = [],
  onHighlightClick,
  selectable,
  onSelectArea,
  page: controlledPage,
  onPageChange,
  zoom: controlledZoom,
  onZoomChange,
  onLoaded,
  toolbarExtra,
  className,
  minHeight = 480,
  compact,
  notice,
  hideToolbar,
  selecting: controlledSelecting,
  onSelectingChange,
  onViewInfo,
  titleExtra,
  onPickPoint,
  selectHint,
  textTargets,
  onTextTargetClick,
  renderOverlay,
  onDocument,
}: PdfViewerProps) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const renderTask = useRef<RenderTask | null>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [internalPage, setInternalPage] = useState(0);
  const [internalZoom, setInternalZoom] = useState<ZoomState>({ mode: "fit-width", scale: 1 });
  const [viewport, setViewport] = useState<PageViewport | null>(null);
  const [containerSize, setContainerSize] = useState({ w: 800, h: 800 });
  const [fullscreen, setFullscreen] = useState(false);
  const [internalSelecting, setInternalSelecting] = useState(false);
  const selecting = controlledSelecting ?? internalSelecting;
  const setSelecting = (v: boolean | ((s: boolean) => boolean)) => {
    const next = typeof v === "function" ? v(selecting) : v;
    if (onSelectingChange) onSelectingChange(next);
    else setInternalSelecting(next);
  };
  const [drag, setDrag] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);

  const page = controlledPage ?? internalPage;
  const zoom = controlledZoom ?? internalZoom;
  const numPages = pdf?.numPages ?? 0;

  const setPage = useCallback(
    (p: number) => {
      const clamped = Math.max(0, Math.min(p, Math.max(0, numPages - 1)));
      if (onPageChange) onPageChange(clamped);
      else setInternalPage(clamped);
    },
    [numPages, onPageChange],
  );
  const setZoom = useCallback(
    (z: ZoomState) => (onZoomChange ? onZoomChange(z) : setInternalZoom(z)),
    [onZoomChange],
  );

  // ---- load document
  useEffect(() => {
    if (!src) {
      setPdf(null);
      return;
    }
    let cancelled = false;
    let task: { destroy: () => Promise<void> } | null = null;
    setLoading(true);
    setError(null);
    (async () => {
      try {
        const res = await fetch(`/api${src}`, { credentials: "same-origin" });
        if (!res.ok) {
          let msg = `Could not load PDF (${res.status})`;
          try {
            msg = (await res.json()).detail ?? msg;
          } catch {
            /* ignore */
          }
          throw new Error(msg);
        }
        const data = new Uint8Array(await res.arrayBuffer());
        const pdfjs = await loadPdfJs();
        const loadingTask = pdfjs.getDocument({ data, enableXfa: false });
        task = loadingTask;
        const doc = await loadingTask.promise;
        if (cancelled) {
          loadingTask.destroy();
          return;
        }
        setPdf(doc);
        onLoaded?.(doc.numPages);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load PDF");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      task?.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src, reloadKey]);

  useEffect(() => {
    onDocument?.(pdf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pdf]);

  // keep page in range when document changes
  useEffect(() => {
    if (pdf && page >= pdf.numPages) setPage(pdf.numPages - 1);
  }, [pdf, page, setPage]);

  // ---- observe container size
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      setContainerSize({ w: entry.contentRect.width, h: entry.contentRect.height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // ---- render current page
  useEffect(() => {
    if (!pdf || !canvasRef.current) return;
    let cancelled = false;
    (async () => {
      const p = await pdf.getPage(Math.min(page, pdf.numPages - 1) + 1);
      if (cancelled) return;
      const base = p.getViewport({ scale: 1 });
      const pad = 32;
      let scale = zoom.scale;
      if (zoom.mode === "fit-width") scale = Math.max(0.2, (containerSize.w - pad) / base.width);
      if (zoom.mode === "fit-page") scale = Math.max(0.2, Math.min((containerSize.w - pad) / base.width, (containerSize.h - pad) / base.height));
      const vp = p.getViewport({ scale });
      const canvas = canvasRef.current!;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.floor(vp.width * ratio);
      canvas.height = Math.floor(vp.height * ratio);
      canvas.style.width = `${Math.floor(vp.width)}px`;
      canvas.style.height = `${Math.floor(vp.height)}px`;
      renderTask.current?.cancel();
      const task = p.render({
        canvas,
        viewport: vp,
        transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined,
      });
      renderTask.current = task;
      try {
        await task.promise;
        if (!cancelled) {
          setViewport(vp);
          onViewInfo?.({ numPages: pdf.numPages, scale: vp.scale });
        }
      } catch {
        /* cancelled */
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pdf, page, zoom.mode, zoom.scale, containerSize.w, containerSize.h]);

  // ---- fullscreen
  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === wrapperRef.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else wrapperRef.current?.requestFullscreen?.();
  };

  const currentScale = viewport?.scale ?? zoom.scale;
  const zoomBy = (factor: number) => setZoom({ mode: "custom", scale: Math.max(0.25, Math.min(5, currentScale * factor)) });

  // ---- coordinate conversion (PyMuPDF top-left points <-> viewport pixels)
  const toViewport = (rect: number[]) => {
    if (!viewport) return null;
    const [vx0, , , vy1] = viewport.viewBox;
    const a = viewport.convertToViewportPoint(vx0 + rect[0], vy1 - rect[1]);
    const b = viewport.convertToViewportPoint(vx0 + rect[2], vy1 - rect[3]);
    const r = [a[0], a[1], b[0], b[1]] as number[];
    return { left: Math.min(r[0], r[2]), top: Math.min(r[1], r[3]), width: Math.abs(r[2] - r[0]), height: Math.abs(r[3] - r[1]) };
  };
  const toPdf = (x: number, y: number) => {
    if (!viewport) return [0, 0];
    const [vx0, , , vy1] = viewport.viewBox;
    const [ux, uy] = viewport.convertToPdfPoint(x, y);
    return [ux - vx0, vy1 - uy];
  };

  const selectionActive = selectable && selecting;
  const overlayPos = (e: React.PointerEvent | React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  const pageHighlights = highlights.filter((h) => h.page === page);

  return (
    <div ref={wrapperRef} className={cn("flex min-w-0 flex-col overflow-hidden rounded-2xl border bg-card", fullscreen && "rounded-none", className)}>
      {hideToolbar ? (
        <div className="flex h-10 items-center gap-2 border-b px-3">
          <div className="min-w-0 flex-1 truncate text-sm font-medium">{title}</div>
          {titleExtra}
        </div>
      ) : (
      <div className="flex flex-wrap items-center gap-1 border-b px-2 py-1.5">
        {title && <div className="mr-2 min-w-0 truncate px-1 text-sm font-medium max-sm:basis-full max-sm:pb-0.5">{title}</div>}
        <div className="flex items-center">
          <Button variant="ghost" size="icon-sm" onClick={() => setPage(page - 1)} disabled={page <= 0} aria-label="Previous page">
            <ChevronLeft />
          </Button>
          <span className="min-w-16 text-center text-xs tabular-nums text-muted-foreground">
            {numPages ? `${page + 1} / ${numPages}` : "–"}
          </span>
          <Button variant="ghost" size="icon-sm" onClick={() => setPage(page + 1)} disabled={page >= numPages - 1} aria-label="Next page">
            <ChevronRight />
          </Button>
        </div>
        <div className="mx-1 h-5 w-px bg-border" />
        <Tooltip content="Zoom out"><Button variant="ghost" size="icon-sm" onClick={() => zoomBy(1 / 1.2)} aria-label="Zoom out"><ZoomOut /></Button></Tooltip>
        <span className={cn("hidden w-11 text-center text-xs tabular-nums text-muted-foreground sm:inline", compact && "sm:hidden 2xl:inline")}>{Math.round(currentScale * 100)}%</span>
        <Tooltip content="Zoom in"><Button variant="ghost" size="icon-sm" onClick={() => zoomBy(1.2)} aria-label="Zoom in"><ZoomIn /></Button></Tooltip>
        <Tooltip content="Fit to width">
          <Button variant={zoom.mode === "fit-width" ? "secondary" : "ghost"} size="icon-sm" onClick={() => setZoom({ mode: "fit-width", scale: 1 })} aria-label="Fit to width"><MoveHorizontal /></Button>
        </Tooltip>
        <Tooltip content="Fit to page">
          <Button className={cn("max-sm:hidden", compact && "hidden 2xl:inline-flex")} variant={zoom.mode === "fit-page" ? "secondary" : "ghost"} size="icon-sm" onClick={() => setZoom({ mode: "fit-page", scale: 1 })} aria-label="Fit to page"><Expand /></Button>
        </Tooltip>
        {selectable && (
          <Tooltip content="Select an area on the page to replace its text">
            <Button variant={selecting ? "default" : "ghost"} size="sm" className="md:h-7" onClick={() => setSelecting((s) => !s)} aria-label="Select area">
              <Crop /> <span className={cn(compact && "hidden 2xl:inline")}>Select area</span>
            </Button>
          </Tooltip>
        )}
        <div className="flex-1" />
        {toolbarExtra}
        <Tooltip content={fullscreen ? "Exit full screen" : "Full screen"}>
          <Button variant="ghost" size="icon-sm" onClick={toggleFullscreen} aria-label="Full screen">
            {fullscreen ? <Minimize /> : <Maximize />}
          </Button>
        </Tooltip>
      </div>
      )}
      {notice && !selectionActive && <div className="border-b bg-muted/50 px-3 py-1.5 text-xs text-muted-foreground">{notice}</div>}
      {selectionActive && (
        <div className="flex items-center justify-between gap-2 border-b bg-primary/10 px-3 py-1.5 text-xs text-primary">
          <span>{selectHint ?? "Drag a box over the text you want to replace (touch: drag with one finger)."}</span>
          <button type="button" className="font-medium underline" onClick={() => setSelecting(false)}>Cancel</button>
        </div>
      )}
      <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-auto [scrollbar-gutter:stable] bg-[color-mix(in_oklab,var(--muted)_70%,var(--background))]" style={{ minHeight: fullscreen ? undefined : `min(${minHeight}px, 72dvh)` }}>
        {loading && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-muted/40">
            <Spinner className="h-6 w-6" />
          </div>
        )}
        {error && <div className="p-6 text-sm text-destructive">{error}</div>}
        {!src && !error && <div className="flex h-full items-center justify-center p-6 text-sm text-muted-foreground">No document selected</div>}
        <div className={cn("flex min-h-full items-start justify-center p-4", !pdf && "hidden")}>
          <div className="pdf-page relative bg-white shadow-md">
            <canvas ref={canvasRef} />
            {viewport && (
              <div
                className={cn("absolute inset-0", selectionActive && "cursor-crosshair select-none")}
                // Pointer events cover mouse, touch and pen. While selecting, stop the
                // browser from scrolling/zooming on touch so a drag draws the area.
                style={selectionActive ? { touchAction: "none" } : undefined}
                onPointerDown={(e) => {
                  if (!selectionActive || (e.pointerType === "mouse" && e.button !== 0)) return;
                  e.preventDefault();
                  e.currentTarget.setPointerCapture(e.pointerId);
                  const { x, y } = overlayPos(e);
                  setDrag({ x0: x, y0: y, x1: x, y1: y });
                }}
                onPointerMove={(e) => {
                  if (!drag) return;
                  const { x, y } = overlayPos(e);
                  setDrag({ ...drag, x1: x, y1: y });
                }}
                onPointerCancel={() => setDrag(null)}
                onPointerUp={(e) => {
                  if (!drag) return;
                  if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
                  const [ax, ay] = toPdf(Math.min(drag.x0, drag.x1), Math.min(drag.y0, drag.y1));
                  const [bx, by] = toPdf(Math.max(drag.x0, drag.x1), Math.max(drag.y0, drag.y1));
                  setDrag(null);
                  if (Math.abs(bx - ax) > 2 && Math.abs(by - ay) > 2) {
                    onSelectArea?.(page, [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)]);
                    setSelecting(false);
                  } else if (onPickPoint) {
                    const [px, py] = toPdf(drag.x0, drag.y0);
                    onPickPoint(page, px, py);
                    setSelecting(false);
                  }
                }}
              >
                {!selectionActive && textTargets?.filter((t) => t.page === page).map((t) => {
                  const pos = toViewport(t.rect);
                  if (!pos) return null;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      aria-label="Edit this text"
                      data-tid={t.id}
                      onClick={(e) => { e.stopPropagation(); onTextTargetClick?.(t.id); }}
                      className="absolute cursor-text rounded-[2px] outline-1 -outline-offset-1 outline-primary/0 transition-colors hover:bg-primary/8 hover:outline hover:outline-primary/50"
                      style={{ left: pos.left - 1, top: pos.top - 1, width: pos.width + 2, height: pos.height + 2 }}
                    />
                  );
                })}
                {pageHighlights.map((h) => {
                  const pos = toViewport(h.rect);
                  if (!pos) return null;
                  return (
                    <button
                      key={h.id}
                      type="button"
                      title={h.label}
                      onClick={(e) => {
                        e.stopPropagation();
                        onHighlightClick?.(h.id);
                      }}
                      disabled={selectionActive}
                      className={cn(
                        "absolute rounded-[2px] border-[1.5px] transition-shadow",
                        TONES[h.tone ?? "info"],
                        h.active && "ring-2 ring-primary ring-offset-1",
                        !onHighlightClick && "pointer-events-none",
                      )}
                      style={{ left: pos.left - 2, top: pos.top - 2, width: pos.width + 4, height: pos.height + 4 }}
                    />
                  );
                })}
                {renderOverlay?.({ page, scale: viewport.scale, toViewport })}
                {drag && (
                  <div
                    className="absolute border-2 border-primary bg-primary/10"
                    style={{
                      left: Math.min(drag.x0, drag.x1),
                      top: Math.min(drag.y0, drag.y1),
                      width: Math.abs(drag.x1 - drag.x0),
                      height: Math.abs(drag.y1 - drag.y0),
                    }}
                  />
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Two synchronised viewers (shared page + zoom) for before/after comparison. */
export function CompareViewer({
  left,
  right,
  minHeight = 560,
}: {
  left: Omit<PdfViewerProps, "page" | "onPageChange" | "zoom" | "onZoomChange">;
  right: Omit<PdfViewerProps, "page" | "onPageChange" | "zoom" | "onZoomChange">;
  minHeight?: number;
}) {
  const [page, setPage] = useState(0);
  const [zoom, setZoom] = useState<ZoomState>({ mode: "fit-width", scale: 1 });
  return (
    <div className="grid gap-3 xl:grid-cols-2">
      <PdfViewer {...left} page={page} onPageChange={setPage} zoom={zoom} onZoomChange={setZoom} minHeight={minHeight} />
      <PdfViewer {...right} page={page} onPageChange={setPage} zoom={zoom} onZoomChange={setZoom} minHeight={minHeight} />
    </div>
  );
}
