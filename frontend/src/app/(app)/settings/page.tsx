"use client";
import { useState } from "react";
import { toast } from "sonner";
import { Plus, Trash2 } from "lucide-react";
import { useTheme } from "next-themes";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Template, User } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

interface Health { status: string; ocr_available: boolean; task_backend: string; max_upload_mb: number; max_batch_files: number }

export default function SettingsPage() {
  const { user, can } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const { data: health } = useFetch<Health>("/health");
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <PageHeader title="Settings" description="Account, appearance, users, rule templates and system information." />
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Your account</CardTitle></CardHeader>
          <CardContent className="space-y-2 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">Name</span><span>{user?.full_name || "—"}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Email</span><span>{user?.email}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Role</span><Badge variant="secondary" className="capitalize">{user?.role}</Badge></div>
            <div className="flex items-center justify-between border-t pt-3"><span>Dark mode</span><Switch checked={resolvedTheme === "dark"} onCheckedChange={(v) => setTheme(v ? "dark" : "light")} /></div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>System</CardTitle></CardHeader>
          <CardContent className="space-y-2 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">API status</span><Badge variant={health?.status === "ok" ? "success" : "destructive"}>{health?.status ?? "…"}</Badge></div>
            <div className="flex justify-between"><span className="text-muted-foreground">OCR engine</span><Badge variant={health?.ocr_available ? "success" : "warning"}>{health?.ocr_available ? "Available" : "Not installed"}</Badge></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Background processing</span><span>{health?.task_backend === "celery" ? "Celery workers" : "In-process"}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Max file size</span><span>{health?.max_upload_mb} MB</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Max files per batch</span><span>{health?.max_batch_files}</span></div>
          </CardContent>
        </Card>
      </div>
      <ApprovalsCard admin={can("admin")} />
      {can("admin") && <UsersCard />}
      <TemplatesCard />
    </div>
  );
}

function ApprovalsCard({ admin }: { admin: boolean }) {
  const { data, setData } = useFetch<{ enabled: boolean; approvers: number }>("/approvals/settings");
  const [busy, setBusy] = useState(false);
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4">
        <div>
          <CardTitle>Second approval for financial edits</CardTitle>
          <CardDescription className="max-w-[62ch]">
            Edits that change an amount, VAT figure, IBAN, BIC or VAT number are saved only after another editor approves them. Both names are recorded in the document&apos;s history.
          </CardDescription>
        </div>
        <Switch
          checked={!!data?.enabled}
          disabled={!admin || !data || busy}
          aria-label="Require a second approval for financial edits"
          onCheckedChange={async (v) => {
            setBusy(true);
            try {
              setData(await api.put<{ enabled: boolean; approvers: number }>("/approvals/settings", { enabled: v }));
              toast.success(v ? "Second approval switched on" : "Second approval switched off");
            } catch (e) {
              toast.error(e instanceof Error ? e.message : "Could not change the setting");
            } finally {
              setBusy(false);
            }
          }}
        />
      </CardHeader>
      {data && (
        <CardContent className="text-sm text-muted-foreground">
          {!admin && "Only admins can change this. "}
          {data.enabled && data.approvers < 2
            ? "Only one person can edit right now, so financial edits are still saved directly. Add another editor to put the check into effect."
            : `${data.approvers} people can approve edits.`}
        </CardContent>
      )}
    </Card>
  );
}

function UsersCard() {
  const { user: me } = useAuth();
  const { data, reload } = useFetch<User[]>("/auth/users");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ email: "", full_name: "", password: "", role: "editor" });
  const [busy, setBusy] = useState(false);
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div><CardTitle>Users</CardTitle><CardDescription>Admins manage users. Editors can upload and edit. Viewers have read-only access.</CardDescription></div>
        <Button size="sm" onClick={() => setOpen(true)}><Plus /> Add user</Button>
      </CardHeader>
      <CardContent className="p-0 max-md:px-4 max-md:pb-4">
        <Table stacked>
          <THead><TR><TH>User</TH><TH>Role</TH><TH>Last sign-in</TH><TH>Active</TH></TR></THead>
          <TBody>
            {(data ?? []).map((u) => (
              <TR key={u.id}>
                <TD><div className="font-medium">{u.full_name || u.email}</div><div className="text-xs text-muted-foreground">{u.email}</div></TD>
                <TD data-label="Role">
                  <NativeSelect className="w-32 md:h-8" value={u.role} disabled={u.id === me?.id}
                    onChange={(e) => api.patch(`/auth/users/${u.id}`, { role: e.target.value }).then(() => { toast.success("Role updated"); reload(true); }).catch((err) => toast.error(err.message))}>
                    <option value="admin">Admin</option>
                    <option value="editor">Editor</option>
                    <option value="viewer">Viewer</option>
                  </NativeSelect>
                </TD>
                <TD data-label="Last sign-in" className="text-sm">{formatDate(u.last_login_at, true)}</TD>
                <TD data-label="Active"><Switch checked={u.is_active} disabled={u.id === me?.id} onCheckedChange={(v) => api.patch(`/auth/users/${u.id}`, { is_active: v }).then(() => reload(true)).catch((err) => toast.error(err.message))} /></TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </CardContent>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>Add user</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5"><Label>Full name</Label><Input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="space-y-1.5"><Label>Email</Label><Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="space-y-1.5"><Label>Temporary password</Label><Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /><p className="text-xs text-muted-foreground">At least 10 characters with letters and numbers.</p></div>
            <div className="space-y-1.5"><Label>Role</Label>
              <NativeSelect value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="editor">Editor</option><option value="viewer">Viewer</option><option value="admin">Admin</option>
              </NativeSelect>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button loading={busy} onClick={async () => {
              setBusy(true);
              try { await api.post("/auth/users", form); toast.success("User created"); setOpen(false); setForm({ email: "", full_name: "", password: "", role: "editor" }); reload(true); }
              catch (e) { toast.error(e instanceof Error ? e.message : "Failed"); } finally { setBusy(false); }
            }}>Create user</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function TemplatesCard() {
  const { can } = useAuth();
  const { data, reload } = useFetch<Template[]>("/rule-templates");
  const [remove, setRemove] = useState<Template | null>(null);
  return (
    <Card>
      <CardHeader><CardTitle>Rule templates</CardTitle><CardDescription>Reusable sets of find-and-replace rules. Create them from the bulk editor.</CardDescription></CardHeader>
      <CardContent>
        {!data?.length ? <p className="text-sm text-muted-foreground">No templates yet.</p> : (
          <ul className="divide-y">
            {data.map((t) => (
              <li key={t.id} className="flex items-start gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{t.name}</div>
                  {t.description && <div className="text-xs text-muted-foreground">{t.description}</div>}
                  <ul className="mt-1 space-y-0.5 text-xs">
                    {t.rules.map((r) => <li key={r.id}>“{r.find}” → “{r.replace}”{r.case_sensitive ? " · case-sensitive" : ""}{r.whole_word ? " · whole words" : ""}</li>)}
                  </ul>
                </div>
                {can("editor") && <Button size="icon-sm" variant="ghost" onClick={() => setRemove(t)} aria-label="Delete template"><Trash2 /></Button>}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <ConfirmDialog open={!!remove} onOpenChange={(o) => !o && setRemove(null)} destructive title="Delete template?" description={`“${remove?.name}” will be deleted.`} confirmLabel="Delete"
        onConfirm={async () => { await api.delete(`/rule-templates/${remove!.id}`); toast.success("Template deleted"); reload(true); }} />
    </Card>
  );
}
