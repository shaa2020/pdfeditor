# DocuFlow SaaS invoicing: product and UX design

Status: design proposal for the additive SaaS upgrade. Existing PDF, bulk editing, OCR, validation, version history, approvals, and audit workflows remain supported.

## Product direction

DocuFlow becomes a multi-business invoicing workspace with the existing document and PDF editing tools available alongside it. Each business has its own customers, catalog, invoice numbering, team members, settings, and files. Existing company and document records are retained and associated with a default workspace during migration.

The first delivery covers invoicing and business operations without online checkout. PayPal, Apple Pay, Google Pay, card checkout, QR payment codes, and automatic payment reconciliation are deferred to a later milestone. The design reserves an invoice payment area so checkout can be added without replacing the invoice flow.

## Main navigation

Keep current destinations and add a separate **Invoicing** group:

- Dashboard
- Invoices
- Customers
- Products & services
- Reports
- Companies and documents
- PDF editor
- Bulk editor
- Approvals
- Editing history
- Settings

The active business/workspace selector stays in the app header. User and workspace settings remain accessible from the existing account/settings area.

## Key screens

### Invoices

A searchable, filterable table with invoice number, customer, issue date, due date, total, and status. Summary cards show draft, outstanding, overdue, and paid totals. Row actions include open, edit draft, duplicate, download PDF, and record a manual payment.

Statuses: Draft, Issued, Sent, Partially paid, Paid, Overdue, Void. Status changes and manual payments are recorded in the existing audit history. Issued invoices retain their issued PDF and values; corrections use a new version or a jurisdiction-appropriate correction flow rather than silently changing the issued record.

### Create invoice

A focused editor with the form on the left and a live invoice preview on the right:

1. Select the issuing business and customer.
2. Add products/services or freeform line items.
3. Set quantity, unit, unit price, discount, tax rate, and tax inclusion mode.
4. Set invoice date, due date, currency, reference, and notes.
5. Review calculated subtotals and totals.
6. Save draft, issue, download, or send by email.

Invoice number sequences are per issuing business and configurable. The editor validates required seller/customer details and dates before issue. Tax labels/rates and invoice numbering are configurable; no country-specific legal defaults are assumed until the target jurisdiction is confirmed.

### Invoice detail

Show the invoice status, customer, totals, issue/due dates, PDF preview/download, activity timeline, and actions appropriate to its status. Drafts can be edited. Issued invoices can be resent or duplicated. Manual bank/cash payments can be recorded with amount, date, method, and reference. Online checkout and automatic paid updates will attach to this screen in the later PayPal milestone.

### Customers and products/services

Customer records include business/contact details, billing address, tax identifier, preferred currency, and notes. Product/service records include name, description, unit, default price, and optional tax rate. Deletion is blocked when a record is referenced by issued invoices; it can be archived instead.

### Reports

Provide date-range summaries for invoiced, outstanding, overdue, and paid amounts, with filters by business and customer. Export is available as CSV. Reports use invoice snapshots so later edits to a customer or catalog item do not rewrite historical figures.

### Workspace and team

A workspace is the tenant boundary. It contains members, role assignments, business profiles, customers, catalog, invoices, and documents. Existing companies remain business profiles within the workspace; existing editing permissions are retained and scoped to the same workspace. Workspace owners/admins invite and remove members. Users only see data belonging to their workspace.

## SaaS and data rules

- Add workspace and membership records additively; do not repurpose the existing User role or remove current routes.
- Migrate existing users, companies, and related records into a default workspace so existing installations continue to work after upgrade.
- Snapshot seller, customer, line item, currency, and tax details on issue so historical invoices remain stable.
- Store monetary amounts as integer minor units or exact decimal values, never binary floating point.
- Keep existing document storage, PDF versioning, authentication, company separation, and audit behavior.
- Manual payment recording is auditable and supports partial payments. Automated provider reconciliation is deferred.

## Vercel deployment constraints

- Keep the existing Next.js frontend and FastAPI backend deployment arrangement and both current Vercel project configurations.
- Use the existing Supabase/Postgres and private Supabase Storage configuration when deploying through Vercel.
- Use the existing short-step job mode for work that needs multiple requests; do not make invoice creation depend on a persistent worker.
- Keep migrations backward-compatible and safe to apply to an existing database.
- Do not require Docker-only behavior for invoice creation, rendering, or email.
- Validate the documented backend build target: the README currently names `backend/Dockerfile.vercel`, but that file was not present in the inspected branch. Correct the deployment instructions or target based on the actual Vercel configuration before release.
- Keep secrets in Vercel environment variables. PayPal credentials and webhook configuration belong to the later checkout milestone.

## Delivery sequence

1. Add workspace and membership foundation with a data-preserving migration.
2. Build customer and product/service management.
3. Build invoice draft, issue, numbering, totals, PDF generation, and manual payment recording.
4. Add email sending, reminders, CSV reports, and workspace administration.
5. Verify the existing PDF/document workflows still operate within workspace boundaries.
6. Add PayPal platform onboarding and embedded checkout as a separate milestone after the core invoicing flow is stable and PayPal partner requirements are met.

## Open product configuration

Before production invoice defaults are enabled, confirm the issuing business jurisdiction(s), supported currencies, tax behavior, and invoice numbering rules. These settings affect legal invoice content and should be configurable per business rather than hard-coded globally.
