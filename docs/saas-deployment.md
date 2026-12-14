# Deploy the full DocuFlow repository with Vercel

DocuFlow is one GitHub repository with two applications: a Next.js web app in `frontend/` and a FastAPI API in `backend/`. Vercel needs **two projects connected to the same repository**, each with its own Root Directory. This deploys the complete app without splitting the Git repository. The frontend and API talk over HTTPS, and the browser remains on the frontend domain.

## 1. Connect the repository twice

In Vercel, choose **Add New → Project**, import `shaa2020/pdfeditor`, and create:

| Vercel project | Root Directory | Framework |
| --- | --- | --- |
| `docuflow-web` | `frontend` | Next.js |
| `docuflow-api` | `backend` | Other / FastAPI (Python) |

For both projects, keep the same Git repository and production branch. Vercel creates a separate Preview deployment for each project when that branch changes.

The API entry point is `backend/index.py`; Vercel's Python runtime serves the FastAPI app. The existing `backend/Dockerfile` is for Docker hosts, not a Vercel build setting. Do not select a Container preset for this repository.

## 2. Configure the API project's environment

Set these for **Preview and Production** in the `docuflow-api` project:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string with TLS. Supabase `POSTGRES_URL` also works. |
| `SECRET_KEY` | Random secret, at least 32 characters. |
| `ENVIRONMENT` | `production` |
| `COOKIE_SECURE` | `true` |
| `AUTO_MIGRATE` | `true` |
| `TASK_BACKEND` | `steps` for Vercel's short serverless jobs |
| `STORAGE_BACKEND` | `supabase` |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SECRET_KEY` | Server-only Supabase secret/service-role key |
| `SUPABASE_BUCKET` | `documents` (optional; private bucket created on first upload) |
| `RESEND_API_KEY` | Optional; required to email invoices |
| `EMAIL_FROM` | Optional; sender address verified with Resend |
| `ALLOW_REGISTRATION` | `true` so anyone can sign up at `/signup`; each sign-up gets its own workspace. Leave it out (`false`) for invite-only: admins then add users under Settings → Users. |
| `APP_URL` | The frontend's public address, e.g. `https://<web-project>.vercel.app`. Password reset emails link to it. |

Password reset emails are sent with Resend, so set `RESEND_API_KEY` and `EMAIL_FROM` as well. Without them, or without `APP_URL`, "Forgot password?" still answers the same way but no email goes out; an admin can then set a new password under Settings → Users.

Use a pooled PostgreSQL connection supported by Supabase. Never add database or Supabase secrets to the frontend project or any `NEXT_PUBLIC_*` variable. The function's local filesystem is temporary, so keep durable PDF storage in Supabase Storage.

After deploying the API, open `https://<api-project>.vercel.app/api/health`. It should return JSON with `"status":"ok"`.

## 3. Connect the frontend to the API

In the `docuflow-web` project's **Settings → Environment Variables**, set:

```text
API_URL=https://<api-project>.vercel.app
```

Set the Preview value to the API Preview URL and the Production value to the API Production URL. Do not add a trailing slash. This is a server-side Next.js rewrite: the browser calls same-origin `/api/*`, preserving the secure session cookie.

Redeploy the frontend after adding or changing `API_URL`. Open the frontend's Vercel Preview URL, register the first account (it becomes the workspace admin), and sign in. The Production deployment remains unchanged until you merge the feature branch and Vercel builds the production branch.

## What runs on Vercel

The invoice workflow, PDF editing, database-backed workspace data, and Supabase file storage run through the web and API projects. Vercel's Python functions do not include the Tesseract OCR binary from `backend/Dockerfile`; scanned-document OCR therefore needs the backend deployed on a Docker/container host. Celery workers also require a separate worker host; use `TASK_BACKEND=steps` on Vercel. For the full Docker-based feature set, deploy `backend/` from its existing Dockerfile to a container host, and keep the Next.js frontend on Vercel with `API_URL` pointing to that API.

Payment-provider checkout, QR payment links, automatic payment reconciliation, subscription billing, and country-specific tax/legal rules are not included yet. Set country-specific invoice requirements before using invoices for regulated business activity.
