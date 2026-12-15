"use client";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { CalendarDays, CheckSquare, Circle, CircleDot, Grid3x3, Minus, PenLine, Plus, RefreshCw, Sparkles, Trash2, Type, UserRound, X } from "lucide-react";
import { api } from "@/lib/api";
import type { Change, FormBlank, FormField, FormInfo, FormProfile, JobItem, MarkKind } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner, Switch } from "@/components/ui/misc";
import type { Highlight } from "@/components/pdf/pdf-viewer";
import type { itemApi } from "./item-actions";

type ItemApi = ReturnType<typeof itemApi>;

// ------------------------------------------------------------------ helpers

const live = (c: Change) => c.status !== "rejected";
const sameRect = (a: number[] | undefined, b: number[]) => !!a && a.every((v, i) => Math.abs(v - b[i]) < 0.6);

/** The value a form field has now: the pending edit if there is one, else what the PDF says. */
export function fieldValue(field: FormField, changes: Change[]): string {
  const c = changes.find((x) => x.kind === "form_fill" && x.field_name === field.name && live(x));
  return c ? c.new_text : field.value;
}

/** The change that fills a blank of a flat form, if any. */
export function blankChange(blank: FormBlank, changes: Change[]): Change | undefined {
  return changes.find((c) => live(c) && c.page === blank.page && sameRect(c.form_target, blank.rect));
}

const isOn = (v: string) => !!v && v !== "Off";
export const todayText = () => {
  const d = new Date();
  return `${String(d.getDate()).padStart(2, "0")}-${String(d.getMonth() + 1).padStart(2, "0")}-${d.getFullYear()}`;
};

/** Outlines of the form's fields and blanks on the page, so they can be clicked to fill them in. */
export function formHighlights(info: FormInfo | null, changes: Change[]): Highlight[] {
  if (!info) return [];
  const out: Highlight[] = [];
  for (const f of info.fields) {
    if (f.readonly) continue;
    const v = fieldValue(f, changes);
    const shown = f.type === "checkbox" ? (isOn(v) ? "ticked" : "not ticked") : f.type === "radio" ? (v === f.on_state ? "chosen" : "") : v;
    out.push({ id: `ff:${f.xref}`, page: f.page, rect: f.rect, tone: "form", label: `${f.label || f.name}${shown ? `: ${shown}` : ""}` });
  }
  for (const b of info.blanks) {
    if (blankChange(b, changes)) continue; // the filled-in text shows itself
    out.push({ id: `fb:${b.id}`, page: b.page, rect: b.rect, tone: "form", label: b.label || (b.kind === "checkbox" ? "Tick box" : "Blank") });
  }
  return out;
}

const PROFILE_LABELS: Record<string, string> = {
  full_name: "Full name", first_name: "First name(s)", last_name: "Last name", initials: "Initials",
  date_of_birth: "Date of birth", place_of_birth: "Place of birth", nationality: "Nationality",
  street: "Street", house_number: "House number", address: "Address (street and number)", postcode: "Postcode",
  city: "City", country: "Country", email: "Email", phone: "Phone", iban: "IBAN", bic: "BIC",
  company_name: "Company name", kvk: "KvK number", vat_number: "VAT number", job_title: "Job title", website: "Website",
};
const PROFILE_GROUPS: [string, string[]][] = [
  ["You", ["first_name", "last_name", "full_name", "initials", "date_of_birth", "place_of_birth", "nationality"]],
  ["Address", ["street", "house_number", "postcode", "city", "country"]],
  ["Contact", ["email", "phone"]],
  ["Bank and business", ["iban", "bic", "company_name", "kvk", "vat_number", "job_title", "website"]],
];

// ------------------------------------------------------------------ panel

export function FormPanel({
  ia, info, loading, changes, locked, busy, run, onFocusSpot, onReload, onPlaceMark, onPlaceText, onSign,
}: {
  ia: ItemApi | null;
  info: FormInfo | null;
  loading: boolean;
  changes: Change[];
  locked: boolean;
  busy: boolean;
  run: (fn: () => Promise<JobItem>, success?: string) => Promise<JobItem | undefined>;
  onFocusSpot: (page: number, rect: number[]) => void;
  onReload: () => void;
  onPlaceMark: (mark: MarkKind) => void;
  onPlaceText: (text: string) => void;
  onSign: (page: number, rect: number[]) => void;
}) {
  const [profileOpen, setProfileOpen] = useState(false);
  const [profile, setProfile] = useState<FormProfile | null>(null);
  const [filling, setFilling] = useState(false);
  useEffect(() => {
    api.get<FormProfile>("/form-profile").then(setProfile).catch(() => undefined);
  }, []);
  const hasProfile = !!profile && (Object.keys(profile.values).length > 0 || profile.extra.length > 0);

  const fields = useMemo(() => info?.fields.filter((f) => f.type !== "signature" || !f.readonly) ?? [], [info]);
  const groups = useMemo(() => {
    const out: { name: string; items: FormField[] }[] = [];
    for (const f of fields) {
      const g = out.find((x) => x.name === f.name && f.type === "radio");
      if (g) g.items.push(f);
      else out.push({ name: f.name, items: [f] });
    }
    return out;
  }, [fields]);
  const filled = groups.filter((g) => g.items.some((f) => {
    const v = fieldValue(f, changes);
    return f.type === "checkbox" || f.type === "radio" ? isOn(v) : !!v.trim();
  })).length;
  const missingRequired = groups.filter((g) => g.items[0].required && !g.items.some((f) => isOn(fieldValue(f, changes)) && !!fieldValue(f, changes).trim())).length;
  const flatten = changes.some((c) => c.kind === "form_flatten" && live(c));

  const fill = (name: string, value: string) => ia && run(() => ia.formFill([{ name, value }]));
  const fillBlank = (b: FormBlank, value: string) =>
    ia && run(() => api.post<JobItem>(`${ia.base}/changes/fill-blank`, { page: b.page, rect: b.rect, kind: b.kind, value, font_size: b.font_size, cells: b.cells ?? null, label: b.label }));

  const autofill = async () => {
    if (!ia) return;
    if (!hasProfile) {
      setProfileOpen(true);
      return;
    }
    setFilling(true);
    try {
      const r = await ia.autofill();
      await run(async () => r.item);
      if (r.filled.length) toast.success(`Filled in ${r.filled.length} ${r.filled.length === 1 ? "field" : "fields"}: ${r.filled.slice(0, 4).map((f) => f.label).join(", ")}${r.filled.length > 4 ? "…" : ""}. Check them in the preview.`, { duration: 7000 });
      else toast(r.missing.length ? `Nothing filled in. Add ${r.missing.slice(0, 3).map((k) => PROFILE_LABELS[k] ?? k).join(", ")} to your details first.` : "No empty fields match your details.", { duration: 6000 });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not fill in the form");
    } finally {
      setFilling(false);
    }
  };

  if (loading && !info) return <div className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner /> Looking for form fields…</div>;
  if (!info) return <Button variant="outline" size="sm" onClick={onReload}><RefreshCw /> Find form fields</Button>;
  const blanks = info.blanks;
  const nothing = !groups.length && !blanks.length;

  return (
    <div className="space-y-5 text-sm">
      {/* fill with my details */}
      <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
        <div className="flex items-start gap-2">
          <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
          <div className="flex-1">
            <div className="font-medium">Fill in with my details</div>
            <div className="text-xs text-muted-foreground">Name, address, date, IBAN and so on go into the matching fields. Everything is added as changes you can check first.</div>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={autofill} disabled={locked || !ia || filling || busy || nothing}>{filling ? <Spinner /> : <Sparkles />} Fill in</Button>
          <Button size="sm" variant="outline" onClick={() => setProfileOpen(true)}><UserRound /> {hasProfile ? "My details" : "Add my details"}</Button>
        </div>
      </div>

      {info.xfa && (
        <Notice variant="warning">This form was made with Adobe XFA. Some fields may only show in Adobe Reader. If a field is missing here, click <b>Add text</b> and type on the page instead.</Notice>
      )}
      {info.signed && (
        <Notice variant="warning">This form is already signed. Filling it in changes the file, so the existing signature will no longer be valid.</Notice>
      )}

      {/* quick tools */}
      {!locked && (
        <div className="space-y-1.5">
          <div className="text-xs font-medium text-muted-foreground">Write on the page</div>
          <div className="grid grid-cols-4 gap-1.5">
            <QuickBtn icon={CheckSquare} label="Tick" onClick={() => onPlaceMark("check")} />
            <QuickBtn icon={X} label="Cross" onClick={() => onPlaceMark("cross")} />
            <QuickBtn icon={CircleDot} label="Dot" onClick={() => onPlaceMark("dot")} />
            <QuickBtn icon={Circle} label="Circle" onClick={() => onPlaceMark("circle")} title="Drag around an answer to circle it" />
            <QuickBtn icon={Minus} label="Strike" onClick={() => onPlaceMark("strike")} title="Drag over words to cross them out (“delete as appropriate”)" />
            <QuickBtn icon={CalendarDays} label="Date" onClick={() => onPlaceText(todayText())} title={`Click where today's date (${todayText()}) should go`} />
            <QuickBtn icon={Type} label="Initials" disabled={!profile?.values.initials && !profile?.values.first_name} onClick={() => {
              const v = profile?.values;
              const ini = v?.initials || (v?.first_name ?? "").split(/\s+/).filter(Boolean).map((n) => `${n[0].toUpperCase()}.`).join("");
              onPlaceText(`${ini}${v?.last_name ? ` ${v.last_name}` : ""}`.trim());
            }} title="Click where your initials should go" />
            <QuickBtn icon={PenLine} label="Sign" onClick={() => onSign(-1, [])} title="Draw a signature and place it" />
          </div>
        </div>
      )}

      {nothing && (
        <div className="rounded-lg border border-dashed p-4 text-center text-muted-foreground">
          No fields or blank lines were found in this PDF. Use the tools above or <b>Add text</b> to write anywhere on the page.
          {" "}For a scanned form, run OCR first so labels can be read.
        </div>
      )}

      {/* real form fields */}
      {groups.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="font-semibold">Form fields</div>
            <span className="text-xs text-muted-foreground">{filled} of {groups.length} filled{missingRequired ? ` · ${missingRequired} required left` : ""}</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${(filled / Math.max(1, groups.length)) * 100}%` }} /></div>
          <div className="space-y-3">
            {groups.map((g) => (
              <FieldRow key={`${g.name}:${g.items[0].xref}`} group={g.items} changes={changes} disabled={locked || busy} onFocus={onFocusSpot} onFill={fill} onSign={onSign} />
            ))}
          </div>
          {!locked && (
            <label className="flex items-start gap-3 rounded-lg border p-3">
              <Switch checked={flatten} disabled={busy} onCheckedChange={(on) => ia && run(() => ia.formFlatten(on), on ? "The form will be flattened when you save" : undefined)} />
              <span>
                <span className="block font-medium">Flatten when saving</span>
                <span className="block text-xs text-muted-foreground">Writes the answers onto the page so they can&apos;t be changed any more. Leave off if someone still needs to fill in the rest.</span>
              </span>
            </label>
          )}
        </div>
      )}

      {/* blanks on a flat form */}
      {blanks.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="font-semibold">Blanks on the page</div>
            <span className="text-xs text-muted-foreground">{blanks.filter((b) => blankChange(b, changes)).length} of {blanks.length} filled</span>
          </div>
          <p className="text-xs text-muted-foreground">Lines, boxes and tick boxes found on the page. Type here, or click one on the page.</p>
          <div className="space-y-2.5">
            {blanks.map((b) => (
              <BlankRow key={b.id} blank={b} change={blankChange(b, changes)} disabled={locked || busy} onFocus={onFocusSpot} onFill={fillBlank} />
            ))}
          </div>
        </div>
      )}

      <ProfileDialog open={profileOpen} onOpenChange={setProfileOpen} profile={profile} onSaved={(p) => { setProfile(p); setProfileOpen(false); toast.success("Your details are saved. Only you can see them."); }} />
    </div>
  );
}

function QuickBtn({ icon: Icon, label, onClick, title, disabled }: { icon: typeof Plus; label: string; onClick: () => void; title?: string; disabled?: boolean }) {
  return (
    <Button type="button" variant="outline" size="sm" className="h-auto flex-col gap-0.5 px-1 py-1.5 text-[11px]" title={title ?? label} onClick={onClick} disabled={disabled}>
      <Icon className="!size-4" /> {label}
    </Button>
  );
}

function FieldLabel({ f, htmlFor, onFocus }: { f: FormField; htmlFor?: string; onFocus: () => void }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <Label htmlFor={htmlFor} className="text-xs font-medium">{f.label || f.name}{f.required && <span className="text-destructive"> *</span>}</Label>
      <button type="button" className="shrink-0 text-[11px] text-muted-foreground hover:text-foreground" onClick={onFocus}>p. {f.page + 1}</button>
    </div>
  );
}

function FieldRow({ group, changes, disabled, onFocus, onFill, onSign }: {
  group: FormField[]; changes: Change[]; disabled: boolean;
  onFocus: (page: number, rect: number[]) => void; onFill: (name: string, value: string) => void; onSign: (page: number, rect: number[]) => void;
}) {
  const f = group[0];
  const value = fieldValue(f, changes);
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const id = `form-field-${f.xref}`;
  const focus = () => onFocus(f.page, f.rect);
  const off = disabled || f.readonly;
  const commit = () => { if (text !== value) onFill(f.name, text); };

  if (f.type === "checkbox") {
    return (
      <label id={id} className="flex cursor-pointer items-center gap-2.5" onFocus={focus}>
        <input type="checkbox" className="size-4 shrink-0 accent-primary" checked={isOn(value)} disabled={off} onChange={(e) => onFill(f.name, e.target.checked ? "Yes" : "Off")} />
        <span className="flex-1 text-sm">{f.label || f.name}{f.required && <span className="text-destructive"> *</span>}</span>
        <button type="button" className="text-[11px] text-muted-foreground hover:text-foreground" onClick={focus}>p. {f.page + 1}</button>
      </label>
    );
  }
  if (f.type === "radio") {
    const chosen = group.map((x) => fieldValue(x, changes)).find((v) => isOn(v)) ?? "";
    return (
      <fieldset id={id} className="space-y-1.5">
        <legend className="flex w-full items-baseline justify-between text-xs font-medium">
          <span>{prettyName(f.name)}{f.required && <span className="text-destructive"> *</span>}</span>
          <button type="button" className="text-[11px] font-normal text-muted-foreground hover:text-foreground" onClick={focus}>p. {f.page + 1}</button>
        </legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          {group.map((o) => (
            <label key={o.xref} className="flex cursor-pointer items-center gap-1.5 text-sm" onMouseEnter={() => onFocus(o.page, o.rect)}>
              <input type="radio" name={id} className="size-4 accent-primary" checked={!!o.on_state && chosen === o.on_state} disabled={off} onChange={() => o.on_state && onFill(f.name, o.on_state)} />
              {o.label && o.label !== f.name ? o.label : o.on_state}
            </label>
          ))}
        </div>
      </fieldset>
    );
  }
  if (f.type === "signature") {
    return (
      <div id={id} className="space-y-1.5">
        <FieldLabel f={f} onFocus={focus} />
        <Button type="button" variant="outline" size="sm" disabled={off} onClick={() => onSign(f.page, f.rect)}><PenLine /> Sign here</Button>
      </div>
    );
  }
  if (f.type === "combobox" || f.type === "listbox") {
    const opts = f.options.includes(value) || !value ? f.options : [value, ...f.options];
    return (
      <div id={id} className="space-y-1.5">
        <FieldLabel f={f} htmlFor={`${id}-in`} onFocus={focus} />
        {f.editable_choice ? (
          <>
            <Input id={`${id}-in`} list={`${id}-list`} value={text} disabled={off} onFocus={focus} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()} />
            <datalist id={`${id}-list`}>{f.options.map((o) => <option key={o} value={o} />)}</datalist>
          </>
        ) : (
          <NativeSelect id={`${id}-in`} value={value} disabled={off} onFocus={focus} onChange={(e) => onFill(f.name, e.target.value)}>
            <option value="">—</option>
            {opts.map((o) => <option key={o} value={o}>{o}</option>)}
          </NativeSelect>
        )}
      </div>
    );
  }
  const Comp = f.multiline ? Textarea : Input;
  return (
    <div id={id} className="space-y-1.5">
      <FieldLabel f={f} htmlFor={`${id}-in`} onFocus={focus} />
      <Comp
        id={`${id}-in`}
        value={text}
        disabled={off}
        maxLength={f.maxlen ?? undefined}
        rows={f.multiline ? 3 : undefined}
        placeholder={f.readonly ? "Read-only" : undefined}
        className={cn(f.comb && "font-mono tracking-[0.3em]")}
        onFocus={focus}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => { if (e.key === "Enter" && !(f.multiline && e.shiftKey)) { if (!f.multiline) { e.preventDefault(); commit(); } } }}
      />
      {f.maxlen ? <div className="text-right text-[10px] text-muted-foreground">{text.length} / {f.maxlen}</div> : null}
    </div>
  );
}

const prettyName = (n: string) => n.replace(/\[\d+\]/g, "").split(".").pop()!.replace(/[_-]+/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").trim();

function BlankRow({ blank: b, change, disabled, onFocus, onFill }: {
  blank: FormBlank; change: Change | undefined; disabled: boolean;
  onFocus: (page: number, rect: number[]) => void; onFill: (b: FormBlank, value: string) => void;
}) {
  const value = change?.new_text ?? "";
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const focus = () => onFocus(b.page, b.rect);
  const label = b.label || (b.kind === "checkbox" ? "Tick box" : b.kind === "comb" ? "Letter boxes" : "Blank");
  const commit = () => { if (text !== value) onFill(b, text); };
  if (b.kind === "checkbox") {
    return (
      <label className="flex cursor-pointer items-center gap-2.5">
        <input type="checkbox" className="size-4 shrink-0 accent-primary" checked={!!change} disabled={disabled} onFocus={focus} onChange={(e) => onFill(b, e.target.checked ? "x" : "")} />
        <span className="flex-1">{label}</span>
        <button type="button" className="text-[11px] text-muted-foreground hover:text-foreground" onClick={focus}>p. {b.page + 1}</button>
      </label>
    );
  }
  const Comp = b.kind === "box" && b.rect[3] - b.rect[1] > 30 ? Textarea : Input;
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2">
        <span className="flex items-center gap-1.5 text-xs font-medium">{b.kind === "comb" && <Grid3x3 className="h-3 w-3 text-muted-foreground" />}{label}</span>
        <span className="flex items-center gap-2">
          {change && !disabled && <button type="button" aria-label="Clear" title="Clear" className="text-muted-foreground hover:text-destructive" onClick={() => onFill(b, "")}><Trash2 className="h-3 w-3" /></button>}
          <button type="button" className="text-[11px] text-muted-foreground hover:text-foreground" onClick={focus}>p. {b.page + 1}</button>
        </span>
      </div>
      <Comp
        value={text}
        disabled={disabled}
        rows={Comp === Textarea ? 3 : undefined}
        maxLength={b.kind === "comb" ? b.cells : undefined}
        placeholder={b.kind === "comb" ? `${b.cells} boxes, one character each` : "Type to fill in"}
        className={cn(b.kind === "comb" && "font-mono uppercase tracking-[0.3em]")}
        onFocus={focus}
        onChange={(e) => setText(b.kind === "comb" ? e.target.value.toUpperCase() : e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => { if (e.key === "Enter" && Comp === Input) { e.preventDefault(); commit(); } }}
      />
    </div>
  );
}

// ------------------------------------------------------------------ my details

export function ProfileDialog({ open, onOpenChange, profile, onSaved }: {
  open: boolean; onOpenChange: (o: boolean) => void; profile: FormProfile | null; onSaved: (p: FormProfile) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [extra, setExtra] = useState<{ label: string; value: string }[]>([]);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (!open) return;
    setValues(profile?.values ?? {});
    setExtra(profile?.extra?.length ? profile.extra : []);
  }, [open, profile]);
  const save = async () => {
    setSaving(true);
    try {
      onSaved(await api.put<FormProfile>("/form-profile", { values, extra: extra.filter((e) => e.label.trim() && e.value.trim()) }));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not save your details");
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>My details for forms</DialogTitle>
          <DialogDescription>Saved to your account and only visible to you. Fill in what you use often; leave the rest empty. Don&apos;t store your BSN here.</DialogDescription>
        </DialogHeader>
        <div className="space-y-5">
          {PROFILE_GROUPS.map(([title, keys]) => (
            <div key={title} className="space-y-2">
              <div className="text-sm font-semibold">{title}</div>
              <div className="grid gap-x-3 gap-y-2.5 sm:grid-cols-2">
                {keys.map((k) => (
                  <div key={k} className="space-y-1">
                    <Label htmlFor={`pf-${k}`} className="text-xs">{PROFILE_LABELS[k]}</Label>
                    <Input id={`pf-${k}`} value={values[k] ?? ""} autoComplete="off"
                      placeholder={k === "full_name" ? "From first and last name" : k === "initials" ? "From first name" : k === "date_of_birth" ? "dd-mm-jjjj" : undefined}
                      onChange={(e) => setValues((v) => ({ ...v, [k]: e.target.value }))} />
                  </div>
                ))}
              </div>
            </div>
          ))}
          <div className="space-y-2">
            <div className="text-sm font-semibold">Other answers</div>
            <p className="text-xs text-muted-foreground">For fields with their own name, like a member or client number. The label must match the form&apos;s label.</p>
            {extra.map((e, i) => (
              <div key={i} className="flex gap-2">
                <Input aria-label="Label" placeholder="Label on the form" value={e.label} onChange={(ev) => setExtra((x) => x.map((y, j) => (j === i ? { ...y, label: ev.target.value } : y)))} />
                <Input aria-label="Answer" placeholder="Answer" value={e.value} onChange={(ev) => setExtra((x) => x.map((y, j) => (j === i ? { ...y, value: ev.target.value } : y)))} />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove" onClick={() => setExtra((x) => x.filter((_, j) => j !== i))}><Trash2 /></Button>
              </div>
            ))}
            <Button type="button" variant="outline" size="sm" onClick={() => setExtra((x) => [...x, { label: "", value: "" }])}><Plus /> Add an answer</Button>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={save} disabled={saving}>{saving && <Spinner />} Save my details</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
