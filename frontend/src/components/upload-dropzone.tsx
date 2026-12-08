"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, FileUp, Loader2, UploadCloud, XCircle } from "lucide-react";
import { toast } from "sonner";
import { driveOcr } from "@/lib/ocr";
import { api, getUploadOptions, putFileWithProgress, uploadWithProgress, type UploadOptions } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { UploadResult } from "@/lib/types";
import { Progress } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

interface UploadEntry {
  key: string;
  file: File;
  progress: number;
  state: "queued" | "uploading" | "done" | "error";
  error?: string;
  result?: UploadResult;
}

export function UploadDropzone({
  companyId,
  jobId,
  category = "auto",
  multiple = true,
  maxFiles = 100,
  maxMb: maxMbProp,
  onUploaded,
  compact,
}: {
  companyId?: string | null;
  jobId?: string;
  category?: string;
  multiple?: boolean;
  maxFiles?: number;
  maxMb?: number;
  onUploaded?: (results: UploadResult[]) => void;
  compact?: boolean;
}) {
  const [entries, setEntries] = useState<UploadEntry[]>([]);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const [options, setOptions] = useState<UploadOptions | null>(null);
  useEffect(() => {
    getUploadOptions().then(setOptions).catch(() => undefined);
  }, []);
  const maxMb = maxMbProp ?? options?.max_mb ?? 25;

  const update = (key: string, patch: Partial<UploadEntry>) =>
    setEntries((prev) => prev.map((e) => (e.key === key ? { ...e, ...patch } : e)));

  const start = useCallback(
    async (files: File[]) => {
      const accepted: UploadEntry[] = [];
      const rejected: UploadEntry[] = [];
      files.slice(0, multiple ? maxFiles : 1).forEach((file, i) => {
        const entry: UploadEntry = { key: `${Date.now()}-${i}-${file.name}`, file, progress: 0, state: "queued" };
        if (!file.name.toLowerCase().endsWith(".pdf")) rejected.push({ ...entry, state: "error", error: "Only PDF files are accepted." });
        else if (file.size > maxMb * 1024 * 1024) rejected.push({ ...entry, state: "error", error: `Larger than ${maxMb} MB.` });
        else accepted.push(entry);
      });
      setEntries((prev) => [...accepted, ...rejected, ...prev].slice(0, 300));
      const results: UploadResult[] = [];
      const opts = await getUploadOptions().catch(() => null);
      // Direct: browser -> storage via a signed URL, so big scans are not cut off by the API's body limit.
      const uploadOne = async (entry: UploadEntry): Promise<UploadResult> => {
        const onProgress = (p: number) => update(entry.key, { progress: p * 100 });
        if (opts?.direct) {
          const { key, url } = await api.post<{ key: string; url: string }>("/documents/upload-url", { filename: entry.file.name, size: entry.file.size });
          await putFileWithProgress(url, entry.file, (p) => onProgress(p * 0.9));
          return api.post<UploadResult>("/documents/upload-complete", {
            key, filename: entry.file.name, category, company_id: companyId || null, job_id: jobId || null,
          });
        }
        const form = new FormData();
        form.append("files", entry.file);
        form.append("category", category);
        if (companyId) form.append("company_id", companyId);
        if (jobId) form.append("job_id", jobId);
        const [res] = await uploadWithProgress<UploadResult[]>("/documents/upload", form, onProgress);
        return res;
      };
      // upload a few files in parallel for speed, while reporting per-file progress
      const queue = [...accepted];
      const worker = async () => {
        while (queue.length) {
          const entry = queue.shift()!;
          update(entry.key, { state: "uploading" });
          try {
            const res = await uploadOne(entry);
            results.push(res);
            update(entry.key, res.ok ? { state: "done", progress: 100, result: res } : { state: "error", error: res.error ?? "Rejected" });
          } catch (e) {
            update(entry.key, { state: "error", error: e instanceof Error ? e.message : "Upload failed" });
          }
        }
      };
      await Promise.all([worker(), worker(), worker()]);
      onUploaded?.(results);
      // Scanned PDFs are queued for OCR; run it now, one document at a time.
      const scanned = results.filter((r) => r.ok && r.document?.needs_ocr && r.document.status === "analysing");
      if (scanned.length && multiple) { // single uploads open the editor, which runs OCR itself
        (async () => {
          for (const r of scanned) {
            try {
              await driveOcr(r.document!.id);
              toast.success(`OCR finished: ${r.document!.filename}`);
            } catch (e) {
              toast.error(`OCR failed for ${r.document!.filename}: ${e instanceof Error ? e.message : "error"}`);
            }
          }
        })();
      }
    },
    [category, companyId, jobId, maxFiles, maxMb, multiple, onUploaded],
  );

  return (
    <div className="space-y-3">
      <div
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          start(Array.from(e.dataTransfer.files));
        }}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed text-center transition-colors",
          compact ? "px-4 py-6" : "px-6 py-10",
          dragging ? "border-primary bg-primary/5" : "border-border hover:border-primary/50 hover:bg-muted/40",
        )}
      >
        <UploadCloud className={cn("mb-2 text-primary", compact ? "h-6 w-6" : "h-8 w-8")} />
        <p className="text-sm font-medium">
          {multiple ? "Drag & drop PDF files here, or click to select" : "Drag & drop a PDF here, or click to select"}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          PDF only · max {maxMb} MB per file{multiple ? ` · up to ${maxFiles} files` : ""}
        </p>
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          multiple={multiple}
          className="hidden"
          onChange={(e) => {
            if (e.target.files) start(Array.from(e.target.files));
            e.target.value = "";
          }}
        />
      </div>
      {entries.length > 0 && (
        <ul className="max-h-72 divide-y overflow-y-auto rounded-lg border">
          {entries.map((e) => (
            <li key={e.key} className="flex items-center gap-3 px-3 py-2 text-sm">
              {e.state === "done" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
              ) : e.state === "error" ? (
                <XCircle className="h-4 w-4 shrink-0 text-destructive" />
              ) : e.state === "uploading" ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" />
              ) : (
                <FileUp className="h-4 w-4 shrink-0 text-muted-foreground" />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex justify-between gap-2">
                  <span className="truncate">{e.file.name}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {e.result?.document ? `${e.result.document.page_count} page(s) · ` : ""}
                    {formatBytes(e.file.size)}
                  </span>
                </div>
                {e.state === "uploading" && <Progress value={e.progress} className="mt-1 h-1" />}
                {e.state === "error" && <div className="text-xs text-destructive">{e.error}</div>}
                {e.result?.duplicate_of && <div className="text-xs text-amber-600">An identical file already exists in this company.</div>}
                {e.result?.document?.needs_ocr && <div className="text-xs text-amber-600">Scanned document — OCR will run automatically.</div>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
