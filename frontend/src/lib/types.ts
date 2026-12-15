export type Role = "admin" | "editor" | "viewer";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface Company {
  id: string;
  name: string;
  legal_name: string | null;
  kvk_number: string | null;
  vat_number: string | null;
  address: string | null;
  postal_code: string | null;
  city: string | null;
  country: string | null;
  email: string | null;
  phone: string | null;
  iban: string | null;
  bic?: string | null;
  /** The exact name on the bank account (payee on invoices); falls back to the legal name. */
  account_holder?: string | null;
  /** Print an EPC payment QR code on invoices (needs an IBAN, EUR only). */
  payment_qr?: boolean;
  /** "link": QR opens the public pay page; "bank": EPC transfer code. */
  payment_qr_kind?: "link" | "bank";
  /** Key of the invoice design, see GET /invoice-designs. */
  invoice_template?: string;
  website: string | null;
  has_logo: boolean;
  legal_form?: string | null;
  rsin?: string | null;
  /** Small business scheme (kleineondernemersregeling): no VAT charged. */
  kor_enabled?: boolean;
  invoice_language?: "nl" | "en";
  /** Email payment reminders automatically when an invoice is overdue. */
  reminders_enabled?: boolean;
  /** Days after the due date to send reminders, e.g. "7,14,30". */
  reminder_days?: string;
  /** A Mollie account is connected, so invoices get an iDEAL pay link. */
  online_payments?: boolean;
  online_payments_mode?: "test" | "live" | null;
  /** line-item column names set by hand: {"Netto kg": "quantity"} */
  table_columns?: Record<string, ColumnRole> | null;
  created_at: string;
  updated_at: string;
  document_count: number;
  edited_count: number;
  invoice_count: number;
}

export type CompanyInput = Partial<Omit<Company, "id" | "has_logo" | "online_payments" | "online_payments_mode" | "created_at" | "updated_at" | "document_count" | "edited_count" | "invoice_count">> & { name: string };

export type DocumentStatus =
  | "uploaded"
  | "analysing"
  | "ready"
  | "pending_approval"
  | "processing"
  | "completed"
  | "failed"
  | "requires_review";

export type Category = "sales_invoice" | "purchase_invoice" | "quotation" | "receipt" | "contract" | "other";

export interface DocumentItem {
  id: string;
  filename: string;
  original_filename: string;
  company: { id: string; name: string } | null;
  company_id: string | null;
  category: Category;
  status: DocumentStatus;
  invoice_number: string | null;
  invoice_date: string | null;
  folder_year: number;
  folder_month: number;
  file_size: number;
  page_count: number;
  is_scanned: boolean;
  needs_ocr: boolean;
  ocr_done: boolean;
  is_edited: boolean;
  created_at: string;
  updated_at: string;
  last_edited_at: string | null;
  current_version_id: string | null;
  warnings: string[] | null;
  error: string | null;
}

export interface ChangeResult {
  id: string;
  applied: boolean;
  mode_used: string | null;
  font_used: string | null;
  font_substituted: boolean;
  final_size: number | null;
  inserted_rect: number[] | null;
  verified: boolean;
  overflow: boolean;
  requires_review: boolean;
  warnings: string[];
  error: string | null;
}

export interface Version {
  id: string;
  version_number: number;
  kind: "original" | "edited" | "restored";
  file_size: number;
  page_count: number;
  note: string | null;
  created_at: string;
  based_on_version_id: string | null;
  job_id: string | null;
  changes: Change[] | null;
  results: ChangeResult[] | null;
  rules_applied: Rule[] | null;
  approvals?: VersionApproval[] | null;
  calculation?: CalculationRow[] | null;
  created_by_name: string | null;
}

/** One figure in the calculation record: what changed, by how much and why. */
export interface CalculationRow {
  field_id: string;
  field_type: string;
  label: string;
  line: number | null;
  old: string;
  new: string;
  difference: string | null;
  by: "you" | "calculated";
  why: string;
  formula: string | null;
  status: ChangeStatus;
  change_id?: string;
}

export interface ItemCalculation {
  rows: CalculationRow[];
  outdated: TotalsProposal[];
  /** why figures that should follow from the edits are not recalculated */
  notes?: string[];
}

/** One figure in the invoice calculator; null in a sheet when it wasn't found on the PDF. */
export interface CalcCell {
  field_id: string | null;
  page: number;
  rect: number[];
  /** the figure as printed on the original */
  original: string;
  /** the figure now (after edits) */
  value: string;
  /** for a figure linked by clicking the page: the whole piece of text it sits in */
  line_text: string | null;
  locked: boolean;
}

export type CalcLineColumn = "description" | "quantity" | "unit_price" | "amount";
export type CalcTotalName = "subtotal" | "vat_rate" | "vat_amount" | "total";

export interface CalcSheet {
  decimal: "," | ".";
  lines: { key: string; unit: string | null; cells: Record<CalcLineColumn, CalcCell | null> }[];
  totals: Record<CalcTotalName, CalcCell | null>;
}

export interface CalcCellOut {
  row: string;
  col: CalcLineColumn | CalcTotalName;
  field_id: string | null;
  page: number | null;
  rect: number[] | null;
  line_text: string | null;
  original: string;
  value: string;
  label: string;
  computed: boolean;
  locked: boolean;
  reason: string | null;
}

export type ColumnRole = "description" | "quantity" | "unit_price" | "amount" | "vat_rate" | "ignore";

export interface HeaderCell {
  text: string;
  rect: number[];
  role: ColumnRole;
  saved: boolean;
}

export interface VersionApproval {
  step: "editor" | "second";
  user_id: string | null;
  name: string | null;
  at: string | null;
  note?: string | null;
}

export interface DetectedField {
  id: string;
  field_type: string;
  label: string;
  value: string;
  page: number;
  rect: number[];
  confidence: number;
  source: "text" | "ocr";
  group: string | null;
}

export interface ValidationIssue {
  code: string;
  severity: "error" | "warning" | "info";
  message: string;
  field: string | null;
}

export interface DocumentDetail extends DocumentItem {
  versions: Version[];
  fields: DetectedField[];
  validation: ValidationIssue[] | null;
  field_summary: Record<string, string> | null;
  ocr_summary: { words: number; average_confidence: number; low_confidence_words: number; quality: string } | null;
  analysis: {
    page_count: number;
    is_scanned: boolean;
    needs_ocr: boolean;
    fonts: string[];
    warnings: string[];
    pages: { number: number; width: number; height: number; char_count: number; is_scanned: boolean }[];
  } | null;
}

export type ChangeStatus = "pending" | "approved" | "rejected";

export type MarkKind = "check" | "cross" | "dot" | "circle" | "strike";

/** A fillable field of a PDF form. */
export interface FormField {
  id: string;
  xref: number;
  name: string;
  label: string;
  type: "text" | "checkbox" | "radio" | "combobox" | "listbox" | "signature";
  page: number;
  rect: number[];
  value: string;
  on_state: string | null;
  options: string[];
  required: boolean;
  readonly: boolean;
  multiline: boolean;
  comb: boolean;
  editable_choice: boolean;
  maxlen: number | null;
  font_size: number | null;
}

/** A place on a flat (printed or scanned) form that is meant to be filled in. */
export interface FormBlank {
  id: string;
  kind: "line" | "box" | "checkbox" | "comb";
  page: number;
  rect: number[];
  label: string;
  font_size: number;
  cells?: number;
}

export interface FormInfo {
  fields: FormField[];
  blanks: FormBlank[];
  xfa: boolean;
  signed: boolean;
  pages: number;
}

export interface FormProfile {
  values: Record<string, string>;
  extra: { label: string; value: string }[];
  keys: string[];
}

export interface Change {
  id: string;
  page: number;
  rect: number[];
  original_text: string;
  new_text: string;
  mode: "auto" | "native" | "overlay";
  align: "auto" | "left" | "right" | "center";
  font_size: number | null;
  dx: number;
  dy: number;
  style: { font: string; size: number; color: number; flags: number };
  context: string;
  source: "field" | "rule" | "manual" | "find_replace" | "insert" | "whiteout" | "stamp" | "image" | "add_line";
  /** text (default), or a graphic: white-out box, image (logo/signature) or stamp */
  kind?: "text" | "whiteout" | "image" | "stamp" | "add_line" | "move_area" | "mark" | "comb" | "form_fill" | "form_flatten";
  /** a tick, cross, dot, circle or strike-through drawn on the page */
  mark?: MarkKind;
  /** letter boxes: how many boxes the text is spread over, one character each */
  comb_cells?: number;
  /** a fillable PDF form field: its name in the form */
  field_name?: string;
  /** a blank on a flat form that this change fills in */
  form_target?: number[];
  /** for a line added under the invoice table */
  line_values?: { description: string; quantity: string; unit_price: string; amount: string };
  /** every column of an added line, by its title */
  values?: Record<string, string>;
  /** the parts of an added line; each can be moved on its own (dx/dy in points) */
  cells?: { column: string; label?: string; text: string; dx?: number; dy?: number }[];
  style_override?: StyleOverride | null;
  /** "totals" for figures calculated by the totals helper */
  auto?: string;
  /** for automatic totals: the formula with the numbers, e.g. "125 kg × € 2,65" */
  calc_reason?: string;
  calc_formula?: string;
  insert_only?: boolean;
  stamp_color?: StampColor;
  asset_key?: string;
  cover?: boolean;
  field_type?: string;
  field_label?: string;
  rule_id?: string;
  rule_find?: string;
  ocr: boolean;
  confidence: number | null;
  status: ChangeStatus;
  warnings: string[];
  review_reasons?: string[];
  needs_review: boolean;
  field_id?: string;
  decided?: boolean;
  /** changes an amount, VAT figure, IBAN, BIC or VAT number (may need a second approval) */
  financial?: boolean;
}

export type StampColor = "red" | "green" | "blue" | "black";

export interface StyleOverride {
  font?: string;
  bold?: boolean;
  italic?: boolean;
  color?: number;
  size?: number;
}

export interface FontFamily {
  name: string;
  label: string;
}

export interface TotalsProposal {
  field_id: string;
  field_type: string;
  label: string;
  old: string;
  new: string;
  reason: string;
  formula?: string;
}

export interface Rule {
  id?: string;
  find: string;
  replace: string;
  case_sensitive: boolean;
  whole_word: boolean;
  enabled: boolean;
  scope: "all" | "selected" | "company";
  document_ids: string[];
  company_id: string | null;
  position?: number;
}

export type ItemStatus =
  | "ready"
  | "pending_approval"
  | "requires_review"
  | "queued"
  | "processing"
  | "completed"
  | "no_changes"
  | "awaiting_approval"
  | "failed";

export interface ApprovalHistoryEntry {
  action: "submitted" | "approved" | "returned" | "withdrawn";
  by: string | null;
  at: string;
  note?: string | null;
}

export interface ItemApproval {
  status: "waiting" | "approved" | "returned" | "withdrawn";
  financial_ids: string[];
  submitted_by_id: string;
  submitted_by_name: string | null;
  submitted_at: string;
  decided_by_name?: string | null;
  decided_at?: string | null;
  note?: string | null;
  history: ApprovalHistoryEntry[];
}

/** GET /jobs/{id}/items/{id}/approval */
export interface ApprovalState {
  enabled: boolean;
  required: boolean;
  financial_ids: string[];
  paused_reason: string | null;
  waiting: boolean;
  approval: ItemApproval | null;
  can_decide: boolean;
  can_withdraw: boolean;
}

export interface ChangeSummary {
  id: string;
  label: string;
  from: string;
  to: string;
  page: number;
}

/** GET /approvals */
export interface WaitingApproval {
  job_id: string;
  item_id: string;
  document: { id: string; filename: string; company: { id: string; name: string } | null };
  submitted_by_name: string | null;
  submitted_at: string | null;
  mine: boolean;
  change_count: number;
  financial: ChangeSummary[];
}

export interface ViesResult {
  vat: string;
  status: "valid" | "invalid" | "unavailable";
  name: string | null;
  address: string | null;
  message: string | null;
}

/** GET /jobs/{id}/items/{id}/checks */
export interface ItemChecks {
  issues: ValidationIssue[];
  vies: ViesResult[];
  edited: boolean;
}

export interface CompareLine {
  text: string;
  rect: number[];
}

export interface ComparePage {
  page: number;
  removed: string[];
  added: string[];
  removed_lines?: CompareLine[];
  added_lines?: CompareLine[];
}

export interface JobItem {
  id: string;
  document_id: string;
  document: DocumentItem;
  position: number;
  selected: boolean;
  status: ItemStatus;
  changes: Change[];
  results: ChangeResult[] | null;
  rule_overrides: { disabled_rule_ids?: string[]; extra_rules?: Rule[] };
  validation: ValidationIssue[] | null;
  approval?: ItemApproval | null;
  error: string | null;
  attempts: number;
  result_version_id: string | null;
  base_version_id: string | null;
}

export interface JobCounts {
  total: number;
  completed: number;
  failed: number;
  awaiting_approval: number;
  no_changes: number;
  processing: number;
  progress: number;
}

export interface Job {
  id: string;
  kind: "single" | "bulk";
  name: string;
  company_id: string | null;
  company: { id: string; name: string } | null;
  status: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  counts: JobCounts;
}

export interface JobDetail extends Job {
  items: JobItem[];
  rules: Rule[];
}

export interface Template {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  rules: Rule[];
}

export interface AuditEntry {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  company_id: string | null;
  summary: string;
  details: Record<string, unknown> | null;
  created_at: string;
  user_name: string | null;
}

export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface UploadResult {
  filename: string;
  ok: boolean;
  document: DocumentItem | null;
  error: string | null;
  duplicate_of: string | null;
}

export interface TextLine {
  index: number;
  page: number;
  text: string;
  bbox: number[];
  style: { font: string; size: number; color: number; flags: number } | null;
  source: "text" | "ocr";
  confidence: number | null;
}

export type LineAnchor = { page: number; rect: number[] };
export type LineColumn = { key: string; role: "description" | "quantity" | "unit_price" | "amount" | null; label: string; example: string };
export type LineInfo =
  | { available: false; reason?: string }
  | { available: true; rows: number | null; page: number; columns: LineColumn[] };
