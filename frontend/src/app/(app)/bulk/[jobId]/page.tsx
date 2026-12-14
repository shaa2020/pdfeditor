"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowLeft, BookmarkPlus, Building2, CheckCheck, Download, Eye, FilePlus2, Library, ListFilter, Play, Plus, RefreshCw, RotateCcw, Save, Search, SlidersHorizontal, Trash2, Wand2, XCircle,
} from "lucide-react";
import { api, download, fileUrl, qs } from "@/lib/api";
import type { ChangeResult, DocumentItem, JobDetail, JobItem, PageResult, Rule, Template } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, ErrorBox, JobStatusBadge, Notice, StatusBadge } from "@/components/common";
import { CompanySelect } from "@/components/company-select";
import { ChangeDetail, ChangeList, DecisionBar } from "@/components/editor/change-panels";
import { changeTone, changesKey, itemApi } from "@/components/editor/item-actions";
import { CompareViewer, type Highlight } from "@/components/pdf/pdf-viewer";
import { UploadDropzone } from "@/components/upload-dropzone";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox, Progress, Spinner, Switch, Tooltip } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

const emptyRule = (): Rule => ({ find: "", replace: "", case_sensitive: false, whole_word: true, enabled: true, scope: "all", document_ids: [], company_id: null });

export default function BulkJobPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const router = useRouter();
  const { can } = useAuth();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [rulesDirty, setRulesDirty] = useState(false);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [review, setReview] = useState<JobItem | null>(null);
  const [overrides, setOverrides] = useState<JobItem | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [saveTplOpen, setSaveTplOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [filter, setFilter] = useState("");

  const load = useCallback(async (resetRules = false) => {
    try {
      const j = await api.get<JobDetail>(`/jobs/${jobId}`);
      setJob(j);
      if (resetRules) {
        setRules(j.rules.length ? j.rules : [emptyRule()]);
        setRulesDirty(false);
      }
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load batch");
    }
  }, [jobId]);

  useEffect(() => {
    load(true);
  }, [load]);

  // While processing: editors advance the batch in short steps (each call
  // processes a few documents, so no request runs long); with a background
  // worker the same call just returns the latest state. Viewers only poll.
  useEffect(() => {
    if (job?.status !== "processing") return;
    let cancelled = false;
    (async () => {
      let failures = 0;
      while (!cancelled) {
        try {
          const j = can("editor") ? await api.post<JobDetail>(`/jobs/${jobId}/step`) : await api.get<JobDetail>(`/jobs/${jobId}`);
          if (cancelled) return;
          failures = 0;
          setJob(j);
          if (j.status !== "processing") return;
        } catch {
          if (++failures > 6) {
            if (!cancelled) setError("Lost connection while processing. Reload the page to continue.");
            return;
          }
        }
        await new Promise((r) => setTimeout(r, failures ? 1000 * failures : 800));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [job?.status, jobId, can]);

  const act = async (label: string, fn: () => Promise<unknown>, success?: string) => {
    setBusy(label);
    try {
      const res = await fn();
      if (res && typeof res === "object" && "items" in (res as object) && "rules" in (res as object)) setJob(res as JobDetail);
      if (success) toast.success(success);
      return res;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Action failed");
    } finally {
      setBusy(null);
    }
  };

  const saveRules = async () => {
    const valid = rules.filter((r) => r.find.trim());
    const res = (await act("rules", () => api.put<JobDetail>(`/jobs/${jobId}/rules`, valid.map((r) => ({ ...r, id: undefined })))) as JobDetail | undefined);
    if (res) {
      setRules(res.rules.length ? res.rules : [emptyRule()]);
      setRulesDirty(false);
    }
    return res;
  };

  const preview = async () => {
    if (rulesDirty && !(await saveRules())) return;
    await act("preview", () => api.post<JobDetail>(`/jobs/${jobId}/preview`), "Matches found and ready for review");
  };

  const items = useMemo(() => job?.items ?? [], [job]);
  const visible = items.filter((i) => !filter || i.document.filename.toLowerCase().includes(filter.toLowerCase()));
  const processing = job?.status === "processing";
  const editable = can("editor") && !processing;
  const selectedItems = items.filter((i) => i.selected);
  const readyCount = selectedItems.filter((i) => i.status === "pending_approval" || (i.status === "requires_review" && !i.changes.some((c) => c.status === "pending") && i.changes.some((c) => c.status === "approved"))).length;
  const awaiting = selectedItems.filter((i) => i.changes.some((c) => c.status === "pending")).length;
  const previewed = items.some((i) => i.changes.length > 0 || i.status === "no_changes");
  const counts = job?.counts;

  if (error) return <ErrorBox message={error} onRetry={() => load(true)} />;
  if (!job) return <div className="flex h-96 items-center justify-center"><Spinner className="h-6 w-6" /></div>;

  const setSelected = async (ids: string[], selected: boolean) => {
    await act("select", async () => {
      for (const id of ids) await api.patch(`/jobs/${jobId}/items/${id}`, { selected });
      await load();
    });
  };

  return (
    <div className="mx-auto max-w-[1500px]">
      <div className="mb-5 flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="min-w-0 flex-1">
          <Link href="/bulk" className="tap mb-1 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> Bulk editor</Link>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-2xl font-semibold tracking-tight">{job.name}</h1>
            <JobStatusBadge status={job.status} />
          </div>
          <p className="text-sm text-muted-foreground">{job.company ? <>Restricted to <b>{job.company.name}</b></> : "Documents from any company"} · {items.length} document(s)</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {counts && counts.completed > 0 && <Button variant="outline" onClick={() => download(`/jobs/${jobId}/download`, "batch.zip").catch((e) => toast.error(e.message))}><Download /> Download ZIP ({counts.completed})</Button>}
          {counts && counts.failed > 0 && editable && <Button variant="outline" loading={busy === "retry"} onClick={() => act("retry", () => api.post<JobDetail>(`/jobs/${jobId}/retry`), "Retrying failed documents")}><RotateCcw /> Retry failed ({counts.failed})</Button>}
          {can("editor") && <Button variant="ghost" className="text-destructive" disabled={processing} onClick={() => setDeleteOpen(true)}><Trash2 /> Delete batch</Button>}
        </div>
      </div>

      {/* progress */}
      {counts && (processing || ["completed", "completed_with_errors"].includes(job.status)) && (
        <Card className="mb-4 p-4">
          <div className="mb-2 flex flex-wrap items-center gap-x-6 gap-y-1 text-sm">
            <span className="font-medium">{processing ? "Processing…" : "Processing finished"}</span>
            <span>Total <b>{counts.total}</b></span>
            <span className="text-success">Completed <b>{counts.completed}</b></span>
            <span className="text-destructive">Failed <b>{counts.failed}</b></span>
            <span className="text-amber-600">Awaiting approval <b>{counts.awaiting_approval}</b></span>
            <span className="text-muted-foreground">No changes <b>{counts.no_changes}</b></span>
          </div>
          <Progress value={counts.progress} indicatorClassName={counts.failed ? "bg-amber-500" : "bg-success"} />
        </Card>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_440px]">
        {/* documents */}
        <Card className="min-w-0">
          <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>1. Documents</CardTitle>
              <CardDescription>Only selected documents are previewed and processed.</CardDescription>
            </div>
            {editable && (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={() => setAddOpen(true)}><Library /> Add existing</Button>
                <Button size="sm" onClick={() => setUploadOpen(true)}><FilePlus2 /> Upload PDFs</Button>
              </div>
            )}
          </CardHeader>
          <CardContent className="space-y-3">
            {items.length === 0 ? (
              editable ? <UploadDropzone companyId={job.company_id} jobId={jobId} onUploaded={() => load()} /> : <p className="text-sm text-muted-foreground">No documents in this batch.</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative min-w-48 flex-1">
                    <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                    <Input className="pl-8 md:h-8" placeholder="Filter files…" value={filter} onChange={(e) => setFilter(e.target.value)} />
                  </div>
                  {editable && (
                    <>
                      <Button size="sm" variant="outline" onClick={() => setSelected(items.filter((i) => !i.selected).map((i) => i.id), true)}>Select all</Button>
                      <Button size="sm" variant="outline" onClick={() => setSelected(items.filter((i) => i.selected).map((i) => i.id), false)}>Deselect all</Button>
                      {checked.size > 0 && (
                        <>
                          <Button size="sm" variant="outline" onClick={() => setAssignOpen(true)}><Building2 /> Assign company ({checked.size})</Button>
                          <Button size="sm" variant="ghost" className="text-destructive" onClick={() => act("remove", async () => { for (const id of checked) await api.delete(`/jobs/${jobId}/items/${id}`); setChecked(new Set()); await load(); }, "Removed from batch")}><Trash2 /> Remove ({checked.size})</Button>
                        </>
                      )}
                    </>
                  )}
                </div>
                <ul className="space-y-2 md:hidden">
                  {visible.map((i) => {
                    const approved = i.changes.filter((c) => c.status === "approved").length;
                    const pending = i.changes.filter((c) => c.status === "pending").length;
                    return (
                      <li key={i.id} className={cn("rounded-xl border p-3", checked.has(i.id) && "border-primary/40 bg-accent", !i.selected && "opacity-60")}>
                        <div className="flex items-start gap-3">
                          <Checkbox className="mt-0.5 h-5 w-5" checked={checked.has(i.id)} onCheckedChange={(v) => { const n = new Set(checked); if (v) n.add(i.id); else n.delete(i.id); setChecked(n); }} aria-label={`Check ${i.document.filename}`} />
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-semibold">{i.document.filename}</div>
                            <div className="truncate text-[13px] text-muted-foreground">{i.document.company?.name ?? "Unassigned"}, {i.document.page_count} p{i.document.is_scanned ? ", scanned" : ""}</div>
                          </div>
                          <Switch checked={i.selected} disabled={!editable} onCheckedChange={(v) => setSelected([i.id], v)} aria-label="Include in batch" />
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5 pl-8">
                          <StatusBadge status={i.status} />
                          {approved > 0 && <Badge variant="success">{approved} ok</Badge>}
                          {pending > 0 && <Badge variant="warning">{pending} to review</Badge>}
                          <div className="ml-auto flex gap-1">
                            <Button size="sm" variant="outline" onClick={() => setReview(i)}><Eye /> Review</Button>
                            {editable && <Button size="icon-sm" variant="outline" aria-label="Rules for this document" onClick={() => setOverrides(i)}><SlidersHorizontal /></Button>}
                            {i.result_version_id && <Button size="icon-sm" variant="outline" aria-label="Download edited PDF" onClick={() => download(fileUrl(i.document_id, { versionId: i.result_version_id!, download: true }), i.document.filename).catch((e) => toast.error(e.message))}><Download /></Button>}
                          </div>
                        </div>
                        {i.error && <div className="mt-1.5 pl-8 text-xs text-destructive">{i.error}</div>}
                      </li>
                    );
                  })}
                </ul>
                <div className="hidden overflow-hidden rounded-xl border md:block">
                  <Table>
                    <THead>
                      <TR className="hover:bg-transparent">
                        <TH className="w-8">
                          <Checkbox checked={checked.size === items.length ? true : checked.size ? "indeterminate" : false} onCheckedChange={() => setChecked(checked.size === items.length ? new Set() : new Set(items.map((i) => i.id)))} aria-label="Check all" />
                        </TH>
                        <TH className="w-16">Include</TH>
                        <TH>File</TH>
                        <TH>Company</TH>
                        <TH>Changes</TH>
                        <TH>Status</TH>
                        <TH className="w-24" />
                      </TR>
                    </THead>
                    <TBody>
                      {visible.map((i) => {
                        const approved = i.changes.filter((c) => c.status === "approved").length;
                        const pending = i.changes.filter((c) => c.status === "pending").length;
                        const hasOverrides = (i.rule_overrides?.disabled_rule_ids?.length ?? 0) + (i.rule_overrides?.extra_rules?.length ?? 0) > 0;
                        return (
                          <TR key={i.id} data-state={checked.has(i.id) ? "selected" : undefined} className={!i.selected ? "opacity-60" : undefined}>
                            <TD><Checkbox checked={checked.has(i.id)} onCheckedChange={(v) => { const n = new Set(checked); if (v) n.add(i.id); else n.delete(i.id); setChecked(n); }} aria-label={`Check ${i.document.filename}`} /></TD>
                            <TD><Switch checked={i.selected} disabled={!editable} onCheckedChange={(v) => setSelected([i.id], v)} aria-label="Include in batch" /></TD>
                            <TD className="max-w-64">
                              <div className="truncate font-medium">{i.document.filename}</div>
                              <div className="text-xs text-muted-foreground">{i.document.page_count} {i.document.page_count === 1 ? "page" : "pages"}{i.document.is_scanned ? ", scanned" : ""}{hasOverrides ? ", custom rules" : ""}</div>
                            </TD>
                            <TD className="max-w-40 truncate text-sm">{i.document.company?.name ?? <span className="text-muted-foreground">Unassigned</span>}</TD>
                            <TD className="whitespace-nowrap text-xs">
                              {i.changes.length ? (
                                <span className="flex gap-1">
                                  {approved > 0 && <Badge variant="success">{approved} ok</Badge>}
                                  {pending > 0 && <Badge variant="warning">{pending} review</Badge>}
                                </span>
                              ) : <span className="text-muted-foreground">—</span>}
                            </TD>
                            <TD>
                              <StatusBadge status={i.status} />
                              {i.error && <div className="mt-0.5 max-w-56 text-xs text-destructive">{i.error}</div>}
                            </TD>
                            <TD>
                              <div className="flex justify-end gap-0.5">
                                <Tooltip content="Preview & review changes"><Button size="icon-sm" variant="ghost" onClick={() => setReview(i)}><Eye /></Button></Tooltip>
                                {editable && <Tooltip content="Rules for this document"><Button size="icon-sm" variant="ghost" onClick={() => setOverrides(i)}><SlidersHorizontal /></Button></Tooltip>}
                                {i.result_version_id && <Tooltip content="Download edited PDF"><Button size="icon-sm" variant="ghost" onClick={() => download(fileUrl(i.document_id, { versionId: i.result_version_id!, download: true }), i.document.filename).catch((e) => toast.error(e.message))}><Download /></Button></Tooltip>}
                              </div>
                            </TD>
                          </TR>
                        );
                      })}
                    </TBody>
                  </Table>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        {/* rules & actions */}
        <div className="space-y-4">
          <Card>
            <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>2. Replacement rules</CardTitle>
                <CardDescription>Rules never change unrelated text. Ambiguous matches are flagged.</CardDescription>
              </div>
              {editable && (
                <div className="flex gap-1">
                  <Tooltip content="Load a saved template"><Button size="icon-sm" variant="outline" onClick={() => setTemplateOpen(true)}><Library /></Button></Tooltip>
                  <Tooltip content="Save rules as template"><Button size="icon-sm" variant="outline" disabled={!rules.some((r) => r.find.trim())} onClick={() => setSaveTplOpen(true)}><BookmarkPlus /></Button></Tooltip>
                </div>
              )}
            </CardHeader>
            <CardContent className="space-y-3">
              {rules.map((r, idx) => (
                <RuleRow
                  key={idx}
                  rule={r}
                  disabled={!editable}
                  checkedCount={checked.size}
                  companyId={job.company_id}
                  onChange={(nr) => { setRules(rules.map((x, i) => (i === idx ? nr : x))); setRulesDirty(true); }}
                  onUseChecked={() => { setRules(rules.map((x, i) => (i === idx ? { ...x, scope: "selected", document_ids: items.filter((it) => checked.has(it.id)).map((it) => it.document_id) } : x))); setRulesDirty(true); }}
                  onRemove={() => { setRules(rules.length > 1 ? rules.filter((_, i) => i !== idx) : [emptyRule()]); setRulesDirty(true); }}
                />
              ))}
              {editable && (
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => { setRules([...rules, emptyRule()]); setRulesDirty(true); }}><Plus /> Add rule</Button>
                  <Button size="sm" variant="outline" disabled={!rulesDirty} loading={busy === "rules"} onClick={saveRules}><Save /> Save rules</Button>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>3. Preview & approve</CardTitle>
              <CardDescription>Find every match in the selected documents before anything is changed.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <Button className="w-full" variant="outline" disabled={!editable || !selectedItems.length || !rules.some((r) => r.find.trim() && r.enabled)} loading={busy === "preview"} onClick={preview}>
                <Wand2 /> {previewed ? "Refresh preview" : "Preview matches"}
              </Button>
              {previewed && (
                <>
                  <div className="grid grid-cols-3 gap-2 text-center text-xs">
                    <div className="rounded-lg border p-2"><div className="text-lg font-semibold text-success">{readyCount}</div>ready</div>
                    <div className="rounded-lg border p-2"><div className="text-lg font-semibold text-amber-600">{awaiting}</div>need review</div>
                    <div className="rounded-lg border p-2"><div className="text-lg font-semibold text-muted-foreground">{selectedItems.filter((i) => i.status === "no_changes").length}</div>no matches</div>
                  </div>
                  {awaiting > 0 && (
                    <Notice variant="warning">
                      {awaiting} document(s) contain flagged matches. Open them with <Eye className="inline h-3.5 w-3.5" /> to approve or reject — documents with undecided changes are not processed.
                    </Notice>
                  )}
                  {awaiting > 0 && editable && (
                    <Button size="sm" variant="ghost" className="w-full" loading={busy === "reject-flagged"} onClick={() => act("reject-flagged", async () => {
                      for (const i of selectedItems) {
                        const ids = i.changes.filter((c) => c.status === "pending").map((c) => c.id);
                        if (ids.length) await api.post(`/jobs/${jobId}/items/${i.id}/changes/decide`, { status: "rejected", change_ids: ids });
                      }
                      await load();
                    }, "All flagged matches rejected")}>
                      <XCircle /> Reject all flagged matches
                    </Button>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>4. Process</CardTitle>
              <CardDescription>Approved changes are written to new versions. Originals are never overwritten.</CardDescription>
            </CardHeader>
            <CardContent>
              <Button className="w-full" disabled={!editable || readyCount === 0} loading={busy === "process" || processing} onClick={() => act("process", () => api.post<JobDetail>(`/jobs/${jobId}/process`), "Processing started")}>
                <Play /> Process {readyCount} approved document(s)
              </Button>
            </CardContent>
          </Card>
        </div>
      </div>

      {review && <ReviewDialog jobId={jobId} item={items.find((i) => i.id === review.id) ?? review} readOnly={!editable} onClose={() => setReview(null)} onUpdated={(it) => setJob((j) => (j ? { ...j, items: j.items.map((x) => (x.id === it.id ? it : x)) } : j))} />}
      {overrides && <OverridesDialog jobId={jobId} item={overrides} rules={job.rules} onClose={() => setOverrides(null)} onSaved={() => load()} />}
      <AddExistingDialog open={addOpen} onOpenChange={setAddOpen} job={job} onAdded={(j) => setJob(j)} />
      <Dialog open={uploadOpen} onOpenChange={(o) => { setUploadOpen(o); if (!o) load(); }}>
        <DialogContent className="max-w-xl">
          <DialogHeader><DialogTitle>Upload PDFs to this batch</DialogTitle></DialogHeader>
          {job.company && <p className="text-sm text-muted-foreground">Files are stored in <b>{job.company.name}</b>.</p>}
          <UploadDropzone companyId={job.company_id} jobId={jobId} onUploaded={() => load()} />
        </DialogContent>
      </Dialog>
      <AssignDialog open={assignOpen} onOpenChange={setAssignOpen} job={job} itemIds={[...checked]} onDone={(j) => { setJob(j); setChecked(new Set()); }} />
      <TemplatesDialog open={templateOpen} onOpenChange={setTemplateOpen} jobId={jobId} onApplied={(j) => { setJob(j); setRules(j.rules); setRulesDirty(false); }} />
      <SaveTemplateDialog open={saveTplOpen} onOpenChange={setSaveTplOpen} rules={rules.filter((r) => r.find.trim())} />
      <ConfirmDialog open={deleteOpen} onOpenChange={setDeleteOpen} destructive title="Delete this batch?" description="The batch and its rules are removed. Documents and their saved versions are kept." confirmLabel="Delete batch"
        onConfirm={async () => { await api.delete(`/jobs/${jobId}`); toast.success("Batch deleted"); router.push("/bulk"); }} />
    </div>
  );
}

function RuleRow({ rule, onChange, onRemove, onUseChecked, disabled, checkedCount, companyId }: { rule: Rule; onChange: (r: Rule) => void; onRemove: () => void; onUseChecked: () => void; disabled?: boolean; checkedCount: number; companyId: string | null }) {
  return (
    <div className={`space-y-2 rounded-lg border p-3 ${!rule.enabled ? "opacity-60" : ""}`}>
      <div className="grid grid-cols-[1fr_auto] gap-2">
        <div className="space-y-2">
          <Input className="md:h-8" placeholder="Find text, e.g. ABC Company B.V." value={rule.find} disabled={disabled} onChange={(e) => onChange({ ...rule, find: e.target.value })} />
          <Input className="md:h-8" placeholder="Replace with, e.g. XYZ Company B.V." value={rule.replace} disabled={disabled} onChange={(e) => onChange({ ...rule, replace: e.target.value })} />
        </div>
        <div className="flex flex-col items-center gap-2">
          <Tooltip content={rule.enabled ? "Disable rule" : "Enable rule"}><span><Switch checked={rule.enabled} disabled={disabled} onCheckedChange={(v) => onChange({ ...rule, enabled: v })} /></span></Tooltip>
          {!disabled && <Button size="icon-sm" variant="ghost" onClick={onRemove} aria-label="Remove rule"><Trash2 /></Button>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
        <label className="flex items-center gap-1.5"><Checkbox checked={rule.case_sensitive} disabled={disabled} onCheckedChange={(v) => onChange({ ...rule, case_sensitive: !!v })} /> Case-sensitive</label>
        <label className="flex items-center gap-1.5"><Checkbox checked={rule.whole_word} disabled={disabled} onCheckedChange={(v) => onChange({ ...rule, whole_word: !!v })} /> Whole words</label>
        <div className="flex items-center gap-1.5">
          <ListFilter className="h-3.5 w-3.5 text-muted-foreground" />
          <NativeSelect className="w-auto md:h-7 md:py-0 md:text-xs" value={rule.scope} disabled={disabled} onChange={(e) => onChange({ ...rule, scope: e.target.value as Rule["scope"], company_id: e.target.value === "company" ? rule.company_id ?? companyId : null })}>
            <option value="all">All documents in batch</option>
            <option value="selected">Selected documents ({rule.document_ids.length})</option>
            <option value="company">One company</option>
          </NativeSelect>
        </div>
      </div>
      {rule.scope === "selected" && !disabled && (
        <Button size="sm" variant="outline" className="md:h-7 md:text-xs" disabled={!checkedCount} onClick={onUseChecked}>Use the {checkedCount} checked document(s)</Button>
      )}
      {rule.scope === "company" && <CompanySelect className="md:h-8 md:text-xs" value={rule.company_id} allowNone={false} disabled={disabled || !!companyId} onChange={(id) => onChange({ ...rule, company_id: id })} />}
    </div>
  );
}

function ReviewDialog({ jobId, item, onClose, onUpdated, readOnly }: { jobId: string; item: JobItem; onClose: () => void; onUpdated: (i: JobItem) => void; readOnly?: boolean }) {
  const ia = itemApi(jobId, item.id);
  const [active, setActive] = useState<string | null>(item.changes.find((c) => c.status === "pending")?.id ?? item.changes[0]?.id ?? null);
  const [results, setResults] = useState<ChangeResult[]>([]);
  const [busy, setBusy] = useState(false);
  const key = changesKey(item.changes);
  const done = !!item.result_version_id;

  useEffect(() => {
    if (!item.changes.length || done) return;
    api.get<ChangeResult[]>(ia.resultsUrl(key)).then(setResults).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, done]);

  const run = async (fn: () => Promise<JobItem>) => {
    setBusy(true);
    try { onUpdated(await fn()); } catch (e) { toast.error(e instanceof Error ? e.message : "Failed"); } finally { setBusy(false); }
  };
  const change = item.changes.find((c) => c.id === active);
  const before: Highlight[] = item.changes.map((c) => ({ id: c.id, page: c.page, rect: c.rect, tone: changeTone(c), active: c.id === active, label: `${c.original_text} → ${c.new_text}` }));
  const after: Highlight[] = (done ? item.results ?? [] : results).filter((r) => r.inserted_rect).map((r) => {
    const c = item.changes.find((x) => x.id === r.id);
    return { id: r.id, page: c?.page ?? 0, rect: r.inserted_rect!, tone: c ? changeTone(c) : "info", active: r.id === active };
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-[min(1400px,96vw)] p-4">
        <DialogHeader>
          <DialogTitle className="pr-8 text-base">{item.document.filename}</DialogTitle>
        </DialogHeader>
        {item.error && <Notice variant="error">{item.error}</Notice>}
        {!item.changes.length && !done && <Notice>No changes for this document yet. Run the preview to find matches.</Notice>}
        {item.changes.length > 0 && !readOnly && !done && (
          <DecisionBar changes={item.changes} busy={busy}
            onApproveUnflagged={() => run(() => ia.decide("approved", { only_unflagged: true }))}
            onApproveAll={() => run(() => ia.decide("approved"))}
            onRejectAll={() => run(() => ia.decide("rejected", { change_ids: item.changes.filter((c) => c.status === "pending").map((c) => c.id) }))} />
        )}
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
          <CompareViewer
            minHeight={520}
            left={{ src: fileUrl(item.document_id, { versionId: item.base_version_id ?? undefined }), title: "Original", highlights: before, onHighlightClick: setActive }}
            right={{
              src: done ? fileUrl(item.document_id, { versionId: item.result_version_id! }) : item.changes.length ? ia.previewUrl(key) : null,
              reloadKey: done ? item.result_version_id! : key,
              title: done ? "Processed result" : "Preview",
              highlights: after,
              onHighlightClick: setActive,
            }}
          />
          <div className="max-h-[70vh] space-y-4 overflow-y-auto">
            {change && <ChangeDetail jobId={jobId} itemId={item.id} change={change} result={(done ? item.results ?? [] : results).find((r) => r.id === change.id)} onUpdated={onUpdated} readOnly={readOnly || done} />}
            <div>
              <div className="mb-2 text-sm font-semibold">All changes ({item.changes.length})</div>
              <ChangeList changes={item.changes} activeId={active} readOnly={readOnly || done} onSelect={(c) => setActive(c.id)} onDecide={(c, s) => run(() => ia.update(c.id, { status: s }))} />
            </div>
          </div>
        </div>
        <DialogFooter><Button onClick={onClose}><CheckCheck /> Done</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function OverridesDialog({ jobId, item, rules, onClose, onSaved }: { jobId: string; item: JobItem; rules: Rule[]; onClose: () => void; onSaved: () => void }) {
  const [disabled, setDisabled] = useState<Set<string>>(new Set(item.rule_overrides?.disabled_rule_ids ?? []));
  const [extra, setExtra] = useState<Rule[]>(item.rule_overrides?.extra_rules ?? []);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader><DialogTitle className="pr-8">Rules for {item.document.filename}</DialogTitle></DialogHeader>
        <div className="space-y-2">
          <Label>Batch rules</Label>
          {rules.length === 0 && <p className="text-sm text-muted-foreground">Save batch rules first.</p>}
          {rules.map((r) => (
            <label key={r.id} className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm">
              <span className="min-w-0 truncate">“{r.find}” → “{r.replace}”</span>
              <Switch checked={!disabled.has(r.id!)} onCheckedChange={(v) => { const n = new Set(disabled); if (v) n.delete(r.id!); else n.add(r.id!); setDisabled(n); }} />
            </label>
          ))}
        </div>
        <div className="space-y-2">
          <Label>Extra rules for this document only</Label>
          {extra.map((r, i) => (
            <div key={i} className="flex gap-2">
              <Input className="md:h-8" placeholder="Find" value={r.find} onChange={(e) => setExtra(extra.map((x, j) => (j === i ? { ...x, find: e.target.value } : x)))} />
              <Input className="md:h-8" placeholder="Replace" value={r.replace} onChange={(e) => setExtra(extra.map((x, j) => (j === i ? { ...x, replace: e.target.value } : x)))} />
              <Button size="icon-sm" variant="ghost" onClick={() => setExtra(extra.filter((_, j) => j !== i))}><Trash2 /></Button>
            </div>
          ))}
          <Button size="sm" variant="outline" onClick={() => setExtra([...extra, emptyRule()])}><Plus /> Add rule</Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={busy} onClick={async () => {
            setBusy(true);
            try {
              await api.patch(`/jobs/${jobId}/items/${item.id}`, { rule_overrides: { disabled_rule_ids: [...disabled], extra_rules: extra.filter((r) => r.find.trim()) } });
              toast.success("Document rules saved — refresh the preview to apply them");
              onSaved();
              onClose();
            } catch (e) { toast.error(e instanceof Error ? e.message : "Saving failed"); } finally { setBusy(false); }
          }}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AddExistingDialog({ open, onOpenChange, job, onAdded }: { open: boolean; onOpenChange: (o: boolean) => void; job: JobDetail; onAdded: (j: JobDetail) => void }) {
  const [q, setQ] = useState("");
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const inJob = new Set(job.items.map((i) => i.document_id));
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => {
      api.get<PageResult<DocumentItem>>(`/documents${qs({ q, company_id: job.company_id, page_size: 100 })}`).then((r) => setDocs(r.items)).catch(() => undefined);
    }, 200);
    return () => clearTimeout(t);
  }, [open, q, job.company_id]);
  return (
    <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setPicked(new Set()); }}>
      <DialogContent className="max-w-2xl">
        <DialogHeader><DialogTitle>Add existing documents</DialogTitle></DialogHeader>
        <Input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        <ul className="max-h-96 divide-y overflow-y-auto rounded-lg border">
          {docs.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <Checkbox disabled={inJob.has(d.id)} checked={inJob.has(d.id) || picked.has(d.id)} onCheckedChange={(v) => { const n = new Set(picked); if (v) n.add(d.id); else n.delete(d.id); setPicked(n); }} />
              <div className="min-w-0 flex-1"><div className="truncate">{d.filename}</div><div className="text-xs text-muted-foreground">{d.company?.name ?? "Unassigned"} · {d.invoice_number ?? "—"}</div></div>
              {inJob.has(d.id) && <Badge variant="muted">In batch</Badge>}
            </li>
          ))}
          {!docs.length && <li className="p-6 text-center text-sm text-muted-foreground">No documents found.</li>}
        </ul>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!picked.size} loading={busy} onClick={async () => {
            setBusy(true);
            try {
              onAdded(await api.post<JobDetail>(`/jobs/${job.id}/documents`, { ids: [...picked] }));
              toast.success(`${picked.size} document(s) added`);
              setPicked(new Set());
              onOpenChange(false);
            } catch (e) { toast.error(e instanceof Error ? e.message : "Could not add documents"); } finally { setBusy(false); }
          }}>Add {picked.size || ""}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AssignDialog({ open, onOpenChange, job, itemIds, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; job: JobDetail; itemIds: string[]; onDone: (j: JobDetail) => void }) {
  const [company, setCompany] = useState<string | null>(job.company_id);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader><DialogTitle>Assign {itemIds.length} document(s) to a company</DialogTitle></DialogHeader>
        <p className="text-sm text-muted-foreground">The documents and all their versions are moved into the selected company&apos;s folder.</p>
        <CompanySelect value={company} onChange={setCompany} disabled={!!job.company_id} />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button loading={busy} onClick={async () => {
            setBusy(true);
            try {
              onDone(await api.post<JobDetail>(`/jobs/${job.id}/assign-company`, { item_ids: itemIds, company_id: company }));
              toast.success("Documents assigned");
              onOpenChange(false);
            } catch (e) { toast.error(e instanceof Error ? e.message : "Assignment failed"); } finally { setBusy(false); }
          }}>Assign</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function TemplatesDialog({ open, onOpenChange, jobId, onApplied }: { open: boolean; onOpenChange: (o: boolean) => void; jobId: string; onApplied: (j: JobDetail) => void }) {
  const [templates, setTemplates] = useState<Template[] | null>(null);
  useEffect(() => {
    if (open) api.get<Template[]>("/rule-templates").then(setTemplates).catch(() => setTemplates([]));
  }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader><DialogTitle>Load rule template</DialogTitle></DialogHeader>
        {!templates ? <Spinner /> : templates.length === 0 ? <p className="text-sm text-muted-foreground">No templates saved yet.</p> : (
          <ul className="max-h-96 space-y-2 overflow-y-auto">
            {templates.map((t) => (
              <li key={t.id} className="flex items-start gap-3 rounded-lg border p-3">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{t.name}</div>
                  <div className="text-xs text-muted-foreground">{t.rules.map((r) => `“${r.find}” → “${r.replace}”`).join(" · ")}</div>
                </div>
                <Button size="sm" onClick={async () => {
                  try { onApplied(await api.post<JobDetail>(`/jobs/${jobId}/rules/from-template/${t.id}`)); toast.success("Template rules added"); onOpenChange(false); } catch (e) { toast.error(e instanceof Error ? e.message : "Failed"); }
                }}><RefreshCw /> Add</Button>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}

function SaveTemplateDialog({ open, onOpenChange, rules }: { open: boolean; onOpenChange: (o: boolean) => void; rules: Rule[] }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader><DialogTitle>Save rules as template</DialogTitle></DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1.5"><Label>Name</Label><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="New bank account 2026" /></div>
          <div className="space-y-1.5"><Label>Description</Label><Input value={description} onChange={(e) => setDescription(e.target.value)} /></div>
          <p className="text-xs text-muted-foreground">{rules.length} rule(s) will be saved. Document and company scopes are not stored in templates.</p>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!name.trim()} loading={busy} onClick={async () => {
            setBusy(true);
            try {
              await api.post("/rule-templates", { name, description, rules: rules.map((r) => ({ ...r, id: undefined, scope: "all", document_ids: [], company_id: null })) });
              toast.success("Template saved");
              onOpenChange(false);
            } catch (e) { toast.error(e instanceof Error ? e.message : "Saving failed"); } finally { setBusy(false); }
          }}>Save template</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

