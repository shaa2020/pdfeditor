# DocuFlow: PDF & Invoice Management and Bulk Editing

DocuFlow is a multi-workspace web application for managing company PDFs, editing documents safely, and creating and tracking business invoices. It keeps customer workspaces separate, edits PDFs one at a time or in batches of up to 100, and never overwrites an original file.

| Layer    | Technology |
|----------|------------|
| Frontend | Next.js 16 (App Router), TypeScript, Tailwind CSS v4, shadcn/ui-style components (Radix), Lucide icons, PDF.js |
| Backend  | FastAPI, SQLAlchemy 2, Alembic, PyMuPDF, Tesseract OCR (pytesseract) |
| Data     | PostgreSQL 16, Redis 7 + Celery for background jobs |
| Storage  | Local disk by default; S3-compatible storage via configuration |

**SaaS deployment:** see [the Vercel deployment guide](docs/saas-deployment.md) for frontend and API project setup, environment variables, workspace onboarding, and durable storage.

---

## Features

- **Dashboard:** statistics (companies, documents, invoices, edited documents, pending jobs), quick actions, recent uploads and recent edits.
- **Invoice workspace:** manage customer and product catalogs, create and edit invoice drafts, lock issued invoices with number sequences and seller/customer snapshots, generate PDF previews, email invoices, record partial or full bank/cash/other payments, and review payment history. Invoice totals retain currency-specific precision and are summarized separately by currency. Payment-provider checkout and automatic payment reconciliation are planned for a later phase.
- **Companies:** create, edit and delete companies with name, legal name, KVK number, VAT number, address, postal code, city, country, email, phone, IBAN (checksum-validated), website and logo.
  - Each company has a **year → month folder tree** and its own documents.
  - Companies are strictly separated: rules, moves and batches never mix companies by accident.
- **Document library:** search by text, filename, invoice number or company.
  - Filter by company, category, status, year/month and edited state; sort and paginate.
  - Preview, rename, move between companies, delete with confirmation, and download single files or ZIPs.
- **Single PDF editor:**
  - **Detected fields:** invoice number, dates, reference, parties, addresses, IBAN, KVK, VAT, totals and line items. Click a field to edit it.
  - **Text tool:** find & replace inside the document.
  - **Area tool:** draw a rectangle on the page and type the replacement text.
  - **Change review:** every change is highlighted, shows a live preview result (method, font, verification), and can be adjusted (alignment, font size, offset, mode) and approved or rejected one by one.
  - Saving creates a new version. The original stays untouched.
- **Bulk editor:**
  - Drag & drop 10–100 PDFs with a progress bar per file, or add existing documents.
  - Include or exclude documents, and assign them to a company.
  - Build rule lists:
    - Rule options: case-sensitive, whole word, enable/disable.
    - Scope: all documents, selected documents, or one company.
    - Per-document overrides: extra rules, or disabled rules for that document.
  - Load and save **rule templates**.
  - **Preview** every match first; ambiguous matches are flagged for review.
  - Process in the background with per-file status and progress. Failures are isolated per document, with **retry failed** and **ZIP download** of the results.
- **Editing engine** (`backend/app/services/pdf_engine.py`):
  - **Native replacement:** the original glyphs are removed with PDF redaction (images and vector graphics are left untouched), and new text is written with the embedded font if it contains the glyphs, otherwise with the closest Base-14 font (any substitution is flagged).
  - **Overlay mode:** a background-coloured patch with text on top, for text that can't be replaced natively, such as scanned/OCR documents or text whose removal would damage neighbouring text.
  - Layout is preserved:
    - Numbers at the end of a line stay right-aligned.
    - Text that would run into neighbouring content is shrunk down to `MIN_FONT_SCALE`; if it still doesn't fit, it is flagged as overflow.
  - After every edit, all page text **outside** the edited areas is compared with the original. If anything else changed, the page is rebuilt in overlay mode, and if a difference remains the document is marked *Requires manual review*.
  - **Safety rules:** these matches are never applied silently — they are flagged for review:
    - partial words
    - amounts and financial fields
    - mixed styles
    - OCR text
    - case differences
    - rules with more than `REVIEW_MATCH_THRESHOLD` matches
  - Overlapping changes are rejected as conflicts.
- **Scanned PDFs:** detected automatically and labelled. OCR runs in the background (Tesseract, `eng+nld` by default) with confidence scores; low-confidence text is flagged.
- **Invoice validation:**
  - Required fields are present.
  - Dates are valid, and the due date is not before the invoice date.
  - The IBAN checksum is valid, and the VAT number format is correct.
  - Subtotal + VAT = total; VAT % × subtotal = VAT amount; line items sum to the subtotal.
  - Fields don't disappear after an edit.
- **Viewer:** zoom, fit to width or page, full screen, page navigation, highlighted fields and changes, side-by-side original/edited comparison.
- **Versioning:** every save is a new version linked to its base version, the editing job and the rules applied. Versions can be compared (text diff and side-by-side view) and restored; a restore also creates a new version.
- **Downloads:** clear, unique filenames such as `ABC_Company_Invoice_2026_INV-2026-001_edited.pdf`. Company ZIPs can be filtered by year, month and originals/edited/current, and are organised in `Company/YYYY/MM/` folders.
- **Statuses:** Uploaded, Analysing, Ready, Pending approval, Processing, Completed, Failed, Requires manual review.
- **Editing history & audit log:** every job, saved version, upload, move, delete, login and user change is recorded with the user, time and details.

---

## Quick start with Docker Compose

Requirements: Docker with the Compose plugin.

```bash
cp .env.example .env
# Edit .env and set at least:
#   POSTGRES_PASSWORD=<a strong password>
#   SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
#   PUBLIC_ORIGIN=<the address users open, e.g. https://docs.example.internal>
docker compose up -d --build
```

Open http://localhost:3000. The **first account you register becomes the administrator**. After that, self-registration is closed (unless `ALLOW_REGISTRATION=true`), and admins create users under **Settings → Users**.

Services:

| Service   | Purpose |
|-----------|---------|
| `db`      | PostgreSQL. Data is kept in the `pgdata` volume. |
| `redis`   | Celery broker and result backend. |
| `backend` | FastAPI on port 8000, internal only. It runs `alembic upgrade head` on start. |
| `worker`  | Celery worker for OCR and bulk processing. It shares the `storage` volume with the backend. |
| `web`     | Next.js server, published on `WEB_PORT` (default 3000). It proxies `/api/*` to the backend, so the browser only talks to one origin. |

Uploaded files live in the `storage` volume and are **never** served from a public URL. Every file request goes through the authenticated API.

For production, put a TLS-terminating reverse proxy in front of the `web` service, then set `COOKIE_SECURE=true` and `PUBLIC_ORIGIN=https://…`.

---

## Local development

Requirements: Python 3.12, Node.js 20+ (22 recommended), PostgreSQL 16, Redis 7 (only needed with `TASK_BACKEND=celery`), and Tesseract with the `eng` and `nld` language data (only needed for OCR).

```bash
# Debian/Ubuntu example
sudo apt-get install postgresql redis-server tesseract-ocr tesseract-ocr-nld
```

### 1. Database

```bash
sudo -u postgres psql -c "CREATE USER pdfapp WITH PASSWORD 'pdfapp';"
sudo -u postgres psql -c "CREATE DATABASE pdfapp OWNER pdfapp;"
sudo -u postgres psql -c "CREATE DATABASE pdfapp_test OWNER pdfapp;"   # for the test suite
```

### 2. Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # then set SECRET_KEY (and DATABASE_URL if different)
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

With `TASK_BACKEND=inline` (the default in `.env.example`), background jobs run in a thread pool inside the API process, so Redis and Celery are not needed for development. To use Celery instead, set `TASK_BACKEND=celery` and start a worker:

```bash
celery -A app.workers.celery_app worker --loglevel=INFO
```

API documentation is available at http://localhost:8000/docs.

### 3. Frontend

```bash
cd frontend
npm install                   # also copies the PDF.js worker into public/
cp .env.example .env.local    # API_URL=http://localhost:8000
npm run dev
```

Open http://localhost:3000.

### Tests and checks

```bash
cd backend && source .venv/bin/activate && pytest     # uses the pdfapp_test database
cd frontend && npm run typecheck && npm run lint && npm run build
```

The backend tests cover:
- the PDF engine: native and overlay replacement, layout preservation, verification and font handling
- field detection and invoice validation
- the rule engine's safety flags
- the API: auth and roles, company separation, uploads (including JavaScript-PDF rejection), single editing, bulk processing with failure isolation and retry, versions and restore, ZIP downloads, and OCR

Point the tests at another database with `TEST_DATABASE_URL`.

---

## Deploying to Vercel + Supabase

The repository contains two Vercel projects, both running in `fra1`:
- `backend/` is deployed as a **container image** from `backend/Dockerfile.vercel`, which includes Tesseract so OCR works. Set the project's Framework Preset to **Container**. With the FastAPI preset it runs as a plain Python function without OCR instead.
- `frontend/` is Next.js.

1. **Database and storage.** Install the **Supabase** integration from the Vercel Marketplace on the backend project. It provides `POSTGRES_URL`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` / `SUPABASE_SECRET_KEY`.
   - `POSTGRES_URL` is normalised automatically. The transaction pooler on port 6543 is supported.
   - Files go to a **private** Supabase Storage bucket (`documents`), created on first upload.
2. **Backend environment variables** (Production):

   | Variable | Value |
   |----------|-------|
   | `ENVIRONMENT` | `production` |
   | `SECRET_KEY` | a random string (Secret) |
   | `TASK_BACKEND` | `steps` |
   | `AUTO_MIGRATE` | `true` |
   | `STORAGE_BACKEND` | `supabase` |
   | `MAX_UPLOAD_MB` | `4` |
   | `COOKIE_SECURE` | `true` |
   | `CORS_ORIGINS` | `["https://<frontend domain>"]` |

3. **Frontend environment variable:** set `API_URL=https://<backend domain>`, then deploy (it is read at build time).

Differences from the Docker setup on Vercel:
- **Uploads:** with `STORAGE_BACKEND=supabase` the browser uploads each PDF straight to the private storage bucket through a one-time signed URL (up to `MAX_DIRECT_UPLOAD_MB`, default 50), so the 4.5 MB request-body limit does not apply; the API then reads and ingests the staged file. `MAX_UPLOAD_MB=4` only applies to the fallback multipart upload.
- **Background jobs:** OCR and bulk jobs run in short steps driven by the open browser tab (`TASK_BACKEND=steps`): each request OCRs a page or processes a few documents and saves progress, so no request runs long enough to be dropped by the proxy or a mobile browser. Keep the page open while OCR or a bulk job runs; if it is closed, the work resumes where it stopped when the page is opened again.
- **OCR:** available with the container preset. It runs page by page in those short steps, with progress shown in the editor.
- **Login rate limiting:** applies per function instance.

For Celery workers and uploads larger than 4 MB, run the backend from its Dockerfile on a container host instead, keep Supabase for the database and storage, and point the frontend's `API_URL` at it.

---

## Configuration

All settings are environment variables; see [`backend/.env.example`](backend/.env.example) and [`.env.example`](.env.example). Nothing secret is hard-coded, and the backend refuses to start in production without a `SECRET_KEY`.

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` (or `POSTGRES_URL`) | – | PostgreSQL URL; `postgres://` URLs are converted to the psycopg driver |
| `SECRET_KEY` | – | Required. Used for session token hashing. |
| `TASK_BACKEND` | `inline` | `inline` (thread pool), `celery`, `steps` (browser-driven short requests, for serverless hosts such as Vercel), or `sync` (tests) |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery broker |
| `SESSION_TTL_HOURS` | `12` | Session lifetime |
| `COOKIE_SECURE` | `false` | Set to `true` behind HTTPS |
| `ALLOW_REGISTRATION` | `false` | Allow self-registration after the first admin |
| `CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed browser origins (compose fills this from `PUBLIC_ORIGIN`) |
| `STORAGE_BACKEND` | `local` | `local`, `s3` or `supabase` |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` (or `SUPABASE_SERVICE_ROLE_KEY`), `SUPABASE_BUCKET` | –, –, `documents` | Supabase Storage (private bucket) |
| `AUTO_MIGRATE` | `false` | Apply database migrations on startup |
| `STORAGE_ROOT` | `./storage` | Root folder for local storage |
| `S3_BUCKET`, `S3_PREFIX`, `S3_ENDPOINT_URL`, `S3_REGION` | – | S3 / MinIO settings. Credentials use the standard AWS variables or an instance role. |
| `MAX_UPLOAD_MB` | `25` | Maximum size per PDF |
| `MAX_DIRECT_UPLOAD_MB` | `50` | Maximum size per PDF for direct browser-to-storage uploads (Supabase storage) |
| `MAX_BATCH_FILES` | `100` | Maximum documents per bulk job |
| `MAX_PAGES_PER_DOCUMENT` | `500` | Maximum pages per PDF |
| `REJECT_PDF_JAVASCRIPT` | `true` | Reject PDFs that contain JavaScript or launch actions |
| `REVIEW_MATCH_THRESHOLD` | `10` | More matches than this per rule and document triggers review |
| `MIN_FONT_SCALE` | `0.75` | Smallest allowed shrink factor before an overflow is flagged |
| `OCR_LANGUAGE` / `OCR_DPI` | `eng+nld` / `300` | Tesseract settings |
| `API_URL` (frontend) | `http://localhost:8000` | Backend address used by the Next.js proxy. It is read at build time for `next build`. |

---

## Architecture

```
Browser ──► Next.js (web) ── /api/* proxy ──► FastAPI (backend) ──► PostgreSQL
                                                   │   └──────────► Storage (local / S3)
                                                   └─► Redis ──► Celery worker (OCR, bulk jobs)
```

```
backend/app/
  api/routes/      auth, companies, documents, jobs (single + bulk editing), templates, dashboard/audit
  core/            config, database, security (password hashing, sessions, roles, rate limiting)
  models/          SQLAlchemy models: users, sessions, companies, documents, versions, fields, jobs, rules, templates, audit log
  services/
    pdf_engine.py  text extraction, matching, native/overlay replacement, verification, comparison
    fields.py      invoice field detection (EN/NL labels and patterns, line items)
    validation.py  invoice arithmetic, dates, IBAN, VAT and missing-field checks
    rules.py       rule engine: scopes, matching and review flags
    editing.py     previews, change building and committing new versions
    documents.py   ingestion, versions, filenames, folder structure
    storage.py     local and S3 storage
    ocr.py, zips.py, audit.py
  workers/         Celery app and tasks (shared by the inline and Celery task backends)
frontend/src/
  app/(app)/       dashboard, companies, documents, editor, bulk, history, settings
  components/      UI kit, PDF viewer, editor panels, upload dropzone, document table
  lib/             API client, types, formatting
```

Storage layout (keys are generated by the server; user filenames are only metadata):

```
companies/<company-id>/<yyyy>/<mm>/original/<uuid>.pdf
companies/<company-id>/<yyyy>/<mm>/edited/<uuid>.pdf
unassigned/<yyyy>/<mm>/...
```

The year and month come from the detected invoice date, falling back to the upload date.

---

## Security

- **Authentication:** bcrypt password hashing and server-side sessions. Session tokens are random 256-bit values; only an HMAC-SHA-256 of each token (keyed with `SECRET_KEY`) is stored. They are sent in an `httpOnly`, `SameSite=Lax` cookie, which is `Secure` when configured. Logout revokes the session; disabling a user or resetting their password revokes all of their sessions. Login attempts are rate-limited.
- **Roles:**
  - `admin`: users and settings
  - `editor`: upload, edit, move and delete
  - `viewer`: read-only access, enforced by the API
- **Request checks:** state-changing requests with a foreign `Origin` are rejected, and security headers are set (`nosniff`, frame options, referrer policy).
- **Upload validation:**
  - extension, MIME type and `%PDF` magic bytes
  - size and page limits
  - encrypted or corrupt PDFs are rejected
  - PDFs with JavaScript or launch actions are rejected (configurable)
  - filenames are sanitised
  - SHA-256 duplicate detection
- **File storage:** files are stored under random keys with `0600` permissions and path-traversal protection. Stored files are never overwritten (writes are atomic, and an existing key is refused). They are only reachable through authenticated API endpoints; there are no public file URLs.
- **Database:** row level security is enabled on every table (migration `0002`). The API connects as the table owner and is unaffected, but hosted Postgres REST APIs (such as Supabase's, reachable with its public key) cannot read or change any data.
- **Audit log:** all significant actions are recorded with user, IP and details.

---

## Known limitations

- Native replacement depends on the fonts embedded in the PDF. When a subset font lacks the needed glyphs, a metric-compatible Base-14 font is used, and the change shows a *font substitution* warning.
- Scanned PDFs (and any text found only through OCR) are always edited in overlay mode, because there is no real text layer to replace.
- Field detection is heuristic. It is tuned for English and Dutch invoices and can be corrected through manual area selection.
- Password-protected PDFs are rejected. Remove the password before uploading.
- The inline task backend is meant for development or single-instance use. Use Celery (as in the compose setup) for production.
