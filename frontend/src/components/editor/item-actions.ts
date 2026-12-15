import { api } from "@/lib/api";
import type { FormInfo, MarkKind, ApprovalState, CalcCellOut, CalcSheet, Change, ItemCalculation, ItemChecks, JobDetail, JobItem, LineAnchor, LineInfo, StampColor, StyleOverride, TotalsProposal } from "@/lib/types";

/** API helpers for editing a single job item (single editor and bulk review share them). */
export function itemApi(jobId: string, itemId: string) {
  const base = `/jobs/${jobId}/items/${itemId}`;
  return {
    base,
    previewUrl: (key: string, approvedOnly = false) => `${base}/preview?k=${encodeURIComponent(key)}${approvedOnly ? "&approved_only=true" : ""}`,
    resultsUrl: (key: string, approvedOnly = false) => `${base}/preview-results?k=${encodeURIComponent(key)}${approvedOnly ? "&approved_only=true" : ""}`,
    addField: (fieldId: string, newValue: string) => api.post<JobItem>(`${base}/changes/field`, { field_id: fieldId, new_value: newValue }),
    addRegion: (page: number, rect: number[], newText: string, mode = "auto") =>
      api.post<JobItem>(`${base}/changes/region`, { page, rect, new_text: newText, mode }),
    regionText: (page: number, rect: number[]) =>
      api.post<{ text: string; has_text: boolean; rows: number; columns: number }>(`${base}/region-text`, { page, rect }),
    findReplace: (body: { find: string; replace: string; case_sensitive: boolean; whole_word: boolean }) =>
      api.post<JobItem>(`${base}/changes/find-replace`, body),
    update: (
      changeId: string,
      patch: Partial<Pick<Change, "status" | "new_text" | "align" | "mode" | "dx" | "dy" | "rect" | "stamp_color" | "mark">> & {
        font_size?: number | null;
        style_override?: StyleOverride;
        /** with dx/dy: move only this part (column) of an added line */
        cell?: string;
      },
    ) => api.patch<JobItem>(`${base}/changes/${changeId}`, patch),
    insertText: (body: { page: number; x: number; y: number; text: string; font: string; size: number; color: number; bold: boolean; italic: boolean }) =>
      api.post<JobItem>(`${base}/changes/insert-text`, body),
    whiteout: (page: number, rect: number[]) => api.post<JobItem>(`${base}/changes/whiteout`, { page, rect }),
    moveArea: (page: number, rect: number[]) => api.post<JobItem>(`${base}/changes/move-area`, { page, rect }),
    stamp: (page: number, rect: number[], text: string, color: StampColor) =>
      api.post<JobItem>(`${base}/changes/stamp`, { page, rect, text, color }),
    image: (page: number, rect: number[], dataUrl: string, opts: { cover?: boolean; label?: string } = {}) =>
      api.post<JobItem>(`${base}/changes/image`, { page, rect, data_url: dataUrl, cover: !!opts.cover, label: opts.label ?? "Image" }),
    form: () => api.get<FormInfo>(`${base}/form`),
    formFill: (fields: { name: string; value: string }[]) => api.post<JobItem>(`${base}/changes/form-fill`, { fields }),
    formFlatten: (on: boolean) => api.post<JobItem>(`${base}/changes/form-flatten`, { on }),
    mark: (page: number, rect: number[], mark: MarkKind, color: StampColor = "black") =>
      api.post<JobItem>(`${base}/changes/mark`, { page, rect, mark, color }),
    comb: (page: number, rect: number[], cells: number, text: string) =>
      api.post<JobItem>(`${base}/changes/comb`, { page, rect, cells, text }),
    autofill: (body: { overwrite?: boolean; blanks?: boolean; date_format?: string } = {}) =>
      api.post<{ item: JobItem; filled: { label: string; key: string; value: string }[]; missing: string[] }>(`${base}/form-autofill`, body),
    lineInfo: () => api.get<LineInfo>(`${base}/lines`),
    lineInfoAt: (anchor: LineAnchor) => api.post<LineInfo>(`${base}/lines/info`, { anchor }),
    addLine: (body: { values: Record<string, string>; anchor?: LineAnchor }) => api.post<JobItem>(`${base}/lines`, body),
    replace: (changes: Change[]) => api.put<JobItem>(`${base}/changes`, { changes }),
    totals: () => api.get<TotalsProposal[]>(`${base}/totals`),
    applyTotals: () => api.post<JobItem>(`${base}/changes/totals`),
    fieldsUrl: `${base}/fields`,
    calculator: () => api.get<CalcSheet>(`${base}/calculator`),
    applyCalculator: (cells: CalcCellOut[]) => api.post<JobItem>(`${base}/calculator`, { cells }),
    calculation: () => api.get<ItemCalculation>(`${base}/calculation`),
    checks: (vies = false) => api.get<ItemChecks>(`${base}/checks${vies ? "?vies=true" : ""}`),
    approval: () => api.get<ApprovalState>(`${base}/approval`),
    decideApproval: (decision: "approve" | "return", note?: string) => api.post<JobDetail>(`${base}/approval`, { decision, note: note || null }),
    withdraw: () => api.post<JobDetail>(`${base}/approval/withdraw`),
    remove: (changeId: string) => api.delete<JobItem>(`${base}/changes/${changeId}`),
    decide: (status: "approved" | "rejected" | "pending", opts: { change_ids?: string[]; only_unflagged?: boolean } = {}) =>
      api.post<JobItem>(`${base}/changes/decide`, { status, ...opts }),
  };
}

export function changesKey(changes: Change[]): string {
  const raw = JSON.stringify(changes.map((c) => [c.id, c.status, c.new_text, c.align, c.mode, c.dx, c.dy, c.font_size, c.style_override, c.rect, c.stamp_color, c.mark]));
  let h = 0;
  for (let i = 0; i < raw.length; i++) h = (Math.imul(31, h) + raw.charCodeAt(i)) | 0;
  return `${changes.length}-${(h >>> 0).toString(36)}`;
}

export function changeTone(c: Change): "pending" | "approved" | "rejected" | "flagged" {
  if (c.status === "approved") return "approved";
  if (c.status === "rejected") return "rejected";
  return c.needs_review ? "flagged" : "pending";
}
