"""FastAPI application entry point."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

from app.api.routes import (approvals, auth, automation, backups, companies, dashboard, documents, expenses, exports,
                            forms, invoicing, jobs, payments, sealing, templates)
from app.core.config import get_settings
from app.services import ocr as ocr_service

logging.basicConfig(level=logging.INFO)
settings = get_settings()

if settings.auto_migrate:
    # Runs at import so it also works on hosts that skip ASGI lifespan events.
    from app.core.migrate import upgrade_if_needed

    try:
        upgrade_if_needed()
    except Exception:  # keep serving /api/health so the problem is visible
        logging.getLogger(__name__).exception("Database migration failed")

app = FastAPI(title=settings.app_name, version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Cross-site requests with cookies are blocked by SameSite=Lax; additionally require
    # same-origin for state-changing requests when an Origin header is present.
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        # Behind the Next.js proxy the Host header is the backend address; the
        # host the browser used arrives as X-Forwarded-Host.
        hosts = {request.headers.get("host", "")}
        hosts.update(h.strip() for h in request.headers.get("x-forwarded-host", "").split(",") if h.strip())
        if origin and origin not in settings.cors_origins and origin.split("://", 1)[-1] not in hosts:
            return JSONResponse({"detail": "Cross-origin request rejected."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.exception_handler(DBAPIError)
async def database_guard_handler(request: Request, exc: DBAPIError):
    """The database refuses changes to sealed invoices (seal_guard.py): say so instead of a bare 500."""
    message = str(getattr(exc, "orig", exc))
    if "DocuFlow: " in message and "sealed invoice" in message:
        return JSONResponse({"detail": "This invoice is sealed and can't be changed. Make a credit note or a "
                                       "corrected copy instead."}, status_code=409)
    logging.getLogger(__name__).exception("Database error", exc_info=exc)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    errors = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e.get("loc", []) if p not in ("body", "query"))
        msg = str(e.get("msg", "Invalid value")).removeprefix("Value error, ")
        errors.append(f"{loc}: {msg}" if loc else msg)
    return JSONResponse({"detail": "; ".join(errors) or "Invalid request."}, status_code=422)


for r in (auth.router, approvals.router, companies.router, documents.router, jobs.router, templates.router, dashboard.router,
          invoicing.router, backups.router, payments.router, automation.router, expenses.router, exports.router, sealing.router,
          forms.router):
    app.include_router(r)


@app.get("/api/fonts")
def fonts():
    """Font families offered for text you add or restyle (standard PDF fonts + fonts on the server)."""
    from app.services.pdf_engine import font_families

    return font_families()


@app.get("/")
def root():
    return {"status": "ok", "service": "DocuFlow API", "health": "/api/health", "docs": "/api/docs"}


@app.get("/api/health")
def health(deep: bool = False):
    out = {"status": "ok", "ocr_available": ocr_service.ocr_available(), "task_backend": settings.task_backend,
           "max_upload_mb": settings.max_direct_upload_mb if settings.storage_backend == "supabase" else settings.max_upload_mb, "max_batch_files": settings.max_batch_files}
    try:
        import pyhanko.sign  # noqa: F401  (signing sealed invoices)
        out["seal_available"] = True
    except Exception:  # noqa: BLE001
        out["seal_available"] = False
    if deep:
        # Connectivity check for operators: reports ok/error only, never details.
        from sqlalchemy import text

        from app.core.database import SessionLocal
        from app.services.storage import get_storage

        log = logging.getLogger(__name__)
        try:
            with SessionLocal() as db:
                db.execute(text("SELECT 1 FROM users LIMIT 1"))
            out["database"] = "ok"
        except Exception:
            log.exception("Health check: database")
            out["database"] = "error"
        try:
            get_storage().exists("healthcheck/none.pdf")
            out["storage"] = "ok"
        except Exception:
            log.exception("Health check: storage")
            out["storage"] = "error"
        if "error" in (out["database"], out["storage"]):
            out["status"] = "degraded"
    return out

