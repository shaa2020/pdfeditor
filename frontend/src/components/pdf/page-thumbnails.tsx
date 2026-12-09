"use client";
import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { cn } from "@/lib/utils";

export interface PageMark {
  count: number;
  /** strongest state of the page's changes */
  tone: "pending" | "flagged" | "approved" | "rejected" | "diff";
  label?: string;
}

const MARK: Record<PageMark["tone"], string> = {
  pending: "bg-amber-500 text-white",
  flagged: "bg-red-500 text-white",
  approved: "bg-emerald-600 text-white",
  rejected: "bg-zinc-400 text-white",
  diff: "bg-primary text-primary-foreground",
};

/**
 * A strip of page thumbnails: vertical beside the pages on large screens,
 * horizontal (scrolling) on small ones. Pages are rendered as they scroll into view.
 */
export function PageThumbnails({
  pdf,
  page,
  onPage,
  marks = {},
  className,
  orientation = "vertical",
}: {
  pdf: PDFDocumentProxy | null;
  page: number;
  onPage: (page: number) => void;
  marks?: Record<number, PageMark>;
  className?: string;
  orientation?: "vertical" | "horizontal";
}) {
  const listRef = useRef<HTMLOListElement>(null);
  const numPages = pdf?.numPages ?? 0;

  // keep the current page in view
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(`[data-page="${page}"]`);
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [page, numPages]);

  if (!pdf || numPages < 2) return null;
  const vertical = orientation === "vertical";
  return (
    <nav aria-label="Pages" className={cn("min-h-0 overflow-auto rounded-2xl border bg-card", vertical ? "p-2" : "px-2 py-1.5", className)}>
      <ol ref={listRef} className={cn("flex gap-2", vertical ? "flex-col" : "flex-row")}>
        {Array.from({ length: numPages }, (_, i) => (
          <li key={`${i}`} data-page={i} className="shrink-0">
            <Thumb pdf={pdf} index={i} active={i === page} mark={marks[i]} onClick={() => onPage(i)} width={vertical ? 72 : 30} compact={!vertical} />
          </li>
        ))}
      </ol>
    </nav>
  );
}

function Thumb({ pdf, index, active, mark, onClick, width, compact }: { pdf: PDFDocumentProxy; index: number; active: boolean; mark?: PageMark; onClick: () => void; width: number; compact?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);
  const [aspect, setAspect] = useState(1.414);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => e.isIntersecting && setVisible(true), { rootMargin: "200px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    let task: { cancel: () => void; promise: Promise<unknown> } | null = null;
    (async () => {
      try {
        const p = await pdf.getPage(index + 1);
        if (cancelled || !canvasRef.current) return;
        const base = p.getViewport({ scale: 1 });
        const ratio = Math.min(2, window.devicePixelRatio || 1);
        const vp = p.getViewport({ scale: (width / base.width) * ratio });
        setAspect(base.height / base.width);
        const canvas = canvasRef.current;
        canvas.width = Math.floor(vp.width);
        canvas.height = Math.floor(vp.height);
        task = p.render({ canvas, viewport: vp });
        await task.promise;
      } catch {
        /* cancelled or the document was replaced */
      }
    })();
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [visible, pdf, index, width]);

  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Page ${index + 1}${mark ? `, ${mark.label ?? `${mark.count} change${mark.count === 1 ? "" : "s"}`}` : ""}`}
      aria-current={active ? "page" : undefined}
      className={cn("group relative block rounded-md text-center", compact ? "p-0.5" : "p-1", " transition-colors hover:bg-accent", active && "bg-accent")}
    >
      <canvas
        ref={canvasRef}
        className={cn("block rounded-[3px] bg-white shadow-sm ring-1 ring-border transition", active && "ring-2 ring-primary")}
        style={{ width, height: Math.round(width * aspect) }}
      />
      <span className={cn("block text-[10px] tabular-nums text-muted-foreground", compact ? "sr-only" : "mt-0.5", active && "font-semibold text-foreground")}>{index + 1}</span>
      {mark && mark.count > 0 && (
        <span className={cn("absolute right-0 top-0 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold tabular-nums shadow", MARK[mark.tone])}>
          {mark.count}
        </span>
      )}
    </button>
  );
}
