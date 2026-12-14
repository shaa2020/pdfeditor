// Thin typed client for the FastAPI backend. All requests go to /api (proxied by Next.js).

export class ApiError extends Error {
  status: number;
  /** The response's structured detail, when it is an object (for example compliance findings). */
  detail?: Record<string, unknown>;
  constructor(status: number, message: string, detail?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  let detail: Record<string, unknown> | undefined;
  try {
    const body = await res.json();
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    else if (body.detail && typeof body.detail === "object") {
      detail = body.detail;
      if (typeof body.detail.message === "string") message = body.detail.message;
    }
  } catch {
    /* not json */
  }
  if (res.status === 413) message = "The upload is too large.";
  return new ApiError(res.status, message, detail);
}

export async function request<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(`/api${path}`, {
    credentials: "same-origin",
    ...rest,
    headers: {
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/")) {
    window.dispatchEvent(new CustomEvent("auth:expired"));
  }
  if (!res.ok) throw await parseError(res);
  const type = res.headers.get("content-type") || "";
  if (type.includes("application/json")) return (await res.json()) as T;
  return (await res.blob()) as unknown as T;
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, json?: unknown) => request<T>(path, { method: "POST", json: json ?? {} }),
  put: <T,>(path: string, json?: unknown) => request<T>(path, { method: "PUT", json }),
  patch: <T,>(path: string, json?: unknown) => request<T>(path, { method: "PATCH", json }),
  delete: <T,>(path: string) => request<T>(path, { method: "DELETE" }),
};

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** Upload with progress reporting (fetch has no upload progress events). */
export function uploadWithProgress<T>(
  path: string,
  form: FormData,
  onProgress: (fraction: number) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api${path}`);
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* ignore */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else {
        const detail = (body as { detail?: string } | null)?.detail;
        reject(new ApiError(xhr.status, typeof detail === "string" ? detail : `Upload failed (${xhr.status})`));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload."));
    xhr.send(form);
  });
}

/** PUT a file to an absolute (signed storage) URL with progress; no cookies are sent. */
export function putFileWithProgress(url: string, file: File, onProgress: (fraction: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", "application/pdf");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ApiError(xhr.status, xhr.status === 413 ? "The file is too large for storage." : `Upload to storage failed (${xhr.status})`));
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload."));
    xhr.send(file);
  });
}

export interface UploadOptions { direct: boolean; max_mb: number; max_files: number }
let uploadOptions: Promise<UploadOptions> | null = null;
/** How this server accepts uploads (cached; retried on the next call if it fails). */
export function getUploadOptions(): Promise<UploadOptions> {
  uploadOptions ??= api.get<UploadOptions>("/documents/upload-options").catch((e) => {
    uploadOptions = null;
    throw e;
  });
  return uploadOptions;
}

/** Trigger a browser download from an authenticated endpoint. */
export async function download(path: string, fallbackName: string, init?: RequestInit & { json?: unknown }) {
  const { json, ...rest } = init ?? {};
  const res = await fetch(`/api${path}`, {
    credentials: "same-origin",
    ...rest,
    headers: json !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: json !== undefined ? JSON.stringify(json) : undefined,
  });
  if (!res.ok) throw await parseError(res);
  const blob = await res.blob();
  const disposition = res.headers.get("content-disposition") || "";
  const match = /filename\*=UTF-8''([^;]+)/.exec(disposition) || /filename="([^"]+)"/.exec(disposition);
  const name = match ? decodeURIComponent(match[1]) : fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const fileUrl = (documentId: string, opts: { versionId?: string; which?: "current" | "original"; download?: boolean } = {}) =>
  `/documents/${documentId}/file${qs({ version_id: opts.versionId, which: opts.which, download: opts.download })}`;

/**
 * Share a file from the API through the phone's share sheet (WhatsApp, Mail, Messages…).
 * Returns "shared", "cancelled", or "downloaded" when the device can't share files (then it downloads).
 */
export async function shareFile(path: string, filename: string, text?: string): Promise<"shared" | "cancelled" | "downloaded"> {
  const res = await fetch(`/api${path}`, { credentials: "same-origin" });
  if (!res.ok) throw await parseError(res);
  const blob = await res.blob();
  const file = new File([blob], filename, { type: blob.type || "application/pdf" });
  const data: ShareData = { files: [file], title: filename, ...(text ? { text } : {}) };
  if (typeof navigator !== "undefined" && navigator.canShare?.(data)) {
    try {
      await navigator.share(data);
      return "shared";
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return "cancelled";
      throw e;
    }
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return "downloaded";
}
