// Drives OCR for a document in short steps. Each call to /ocr/step does a few
// seconds of work and saves progress, so no single request runs long (they can
// be dropped by serverless hosts or by mobile browsers). Network errors are
// retried; with a background worker the same loop simply polls for progress.
import { api, ApiError } from "./api";
import type { DocumentItem } from "./types";

export type OcrProgress = { pages_done: number; pages_total: number; finished: boolean; document: DocumentItem };
type Listener = (p: OcrProgress) => void;

const running = new Map<string, { promise: Promise<OcrProgress>; listeners: Set<Listener> }>();
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function isOcrRunning(id: string): boolean {
  return running.has(id);
}

export function driveOcr(id: string, opts: { start?: boolean; onProgress?: Listener } = {}): Promise<OcrProgress> {
  const existing = running.get(id);
  if (existing) {
    if (opts.onProgress) existing.listeners.add(opts.onProgress);
    return existing.promise;
  }
  const listeners = new Set<Listener>(opts.onProgress ? [opts.onProgress] : []);
  const promise = (async () => {
    if (opts.start) {
      try {
        await api.post(`/documents/${id}/ocr`);
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 409)) throw e; // 409: already running -> follow it
      }
    }
    let failures = 0;
    let last = -1;
    for (;;) {
      let p: OcrProgress;
      try {
        p = await api.post<OcrProgress>(`/documents/${id}/ocr/step`);
        failures = 0;
      } catch (e) {
        const retriable = !(e instanceof ApiError) || e.status >= 500 || e.status === 409;
        if (!retriable || ++failures > 6) throw e;
        await sleep(1000 * failures);
        continue;
      }
      listeners.forEach((l) => l(p));
      if (p.finished) {
        if (p.document.status === "failed") throw new Error(p.document.error || "OCR failed");
        return p;
      }
      if (p.pages_done === last) await sleep(1500);
      last = p.pages_done;
    }
  })().finally(() => running.delete(id));
  running.set(id, { promise, listeners });
  return promise;
}
