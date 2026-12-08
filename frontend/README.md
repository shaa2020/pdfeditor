# DocuFlow frontend

Next.js (App Router) + TypeScript + Tailwind CSS v4 + Radix/shadcn-style components + PDF.js.

```bash
npm install                 # also copies the PDF.js worker to public/
cp .env.example .env.local  # API_URL=http://localhost:8000
npm run dev                 # http://localhost:3000
npm run typecheck && npm run lint && npm run build
```

All `/api/*` requests are proxied to the FastAPI backend (`API_URL`), so the session
cookie stays first-party and no file is ever exposed through a public URL.
See the [root README](../README.md) for the full setup.
