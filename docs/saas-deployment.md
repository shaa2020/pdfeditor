# DocuFlow SaaS deployment

DocuFlow can be deployed as two Vercel projects from the same GitHub repository. The frontend and API are separate projects so the existing Next.js `/api/*` proxy can keep the browser on one origin and preserve its secure session cookie.

## 1. Deploy the API

Create a Vercel project for this repository and set its **Root Directory** to `backend`.

Configure these environment variables for Preview and Production:

| Variable | Required | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Yes | PostgreSQL connection string. Use a pooled TLS connection supported by your provider. |
| `SECRET_KEY` | Yes | Random secret of at least 32 characters. |
| `ENVIRONMENT` | Yes | Set to `production`. |
| `COOKIE_SECURE` | Yes | Set to `true` for HTTPS. |
| `AUTO_MIGRATE` | Yes | Set to `true` for the first deployment so the API applies Alembic migrations during startup. You can leave it on; startup checks are protected against concurrent cold starts. |
| `STORAGE_BACKEND` | Yes | Set to `supabase` for durable files; Vercel's function filesystem is temporary. |
| `SUPABASE_URL` | When using Supabase storage | Supabase project URL. |
| `SUPABASE_SECRET_KEY` | When using Supabase storage | Server-only Supabase service key. Never expose it to the browser. |
| `SUPABASE_BUCKET` | No | Private storage bucket name; defaults to `documents`. |
| `RESEND_API_KEY` | To email invoices | Resend API key. |
| `EMAIL_FROM` | To email invoices | Verified sender, for example `Billing <billing@example.com>`. |
| `ALLOW_REGISTRATION` | No | Set `true` only while onboarding new workspaces. |

The API health check is `/api/health`. Keep the database, storage keys, and email key in the API project's environment only.

## 2. Deploy the frontend

Create a second Vercel project for the same repository and set its **Root Directory** to `frontend`. Vercel detects Next.js automatically. Set this environment variable to the deployed API origin, with no trailing slash:

```text
API_URL=https://your-api-project.vercel.app
```

Deploy Preview and Production separately and set the matching API origin for each environment.

## 3. First workspace and migration

Let the first API startup apply the migrations before inviting users. Existing data is assigned to one initial workspace. The first registered user becomes that workspace's administrator. To allow self-service workspaces, set `ALLOW_REGISTRATION=true`; each new registration creates a separate workspace. Turn it off when onboarding should be invite-only.

The browser account remains on the frontend domain. Next.js proxies API requests to the backend, so do not configure a browser-side API URL or expose server secrets as `NEXT_PUBLIC_*` variables.

## Current SaaS scope

The invoice workflow includes customer and product catalogs, draft and issued invoices, invoice PDFs, email delivery through Resend, and manual partial or full payment records. Payment-provider checkout, QR payment links, automatic bank/payment reconciliation, subscription billing, and country-specific tax/legal rules are not included yet. Set the legal invoice requirements for the operating country before using invoices for regulated business activity.
