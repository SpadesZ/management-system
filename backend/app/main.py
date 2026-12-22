# File Path: backend/app/main.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.10

# Validate settings before anything else is imported: several modules read settings at import time, and a
# refused production start must print only the explanation (exit code 1), not a traceback.
from app.core.config import load_settings_or_exit

# M1 follow-up (MS-D131): the API is a runtime process; it never gets the migrator's credentials.
settings = load_settings_or_exit(process="api")

import os  # noqa: E402
import sys  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

import json  # noqa: E402

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from starlette.responses import Response  # noqa: E402

from app.core.reference_errors import register_reference_error_handler  # noqa: E402
from app.api.routers.asset_contracts import router as asset_contracts_router  # noqa: E402
from app.api.routers.assistant import router as assistant_router  # noqa: E402
from app.api.routers.ai_accounts import router as ai_accounts_router  # noqa: E402
from app.api.routers.analytics import router as analytics_router  # noqa: E402
from app.api.routers.api_keys import router as api_keys_router  # noqa: E402
from app.api.routers.approvals import router as approvals_router  # noqa: E402
from app.api.routers.auth import router as auth_router  # noqa: E402
from app.api.routers.costs import router as costs_router  # noqa: E402
from app.api.routers.dashboard import router as dashboard_router  # noqa: E402
from app.api.routers.departments import router as departments_router  # noqa: E402
from app.api.routers.exports import router as exports_router  # noqa: E402
from app.api.routers.gateway import provider_client, router as gateway_router  # noqa: E402
from app.api.routers.lava import router as lava_router  # noqa: E402
from app.api.routers.models import router as models_router  # noqa: E402
from app.api.routers.my import router as my_router  # noqa: E402
from app.api.routers.ops import router as ops_router  # noqa: E402
from app.api.routers.projects import router as projects_router  # noqa: E402
from app.api.routers.resource_limits import router as resource_limits_router  # noqa: E402
from app.api.routers.resource_usage_events import router as resource_usage_events_router  # noqa: E402
from app.api.routers.usage_purposes import router as usage_purposes_router  # noqa: E402
from app.api.routers.usage import router as usage_router  # noqa: E402
from app.api.routers.users import router as users_router  # noqa: E402
from app.api.routers.work_outputs import router as work_outputs_router  # noqa: E402
from app.core.audit import RequestClientAddressMiddleware  # noqa: E402
from app.db.runtime_roles import start_runtime  # noqa: E402
from app.db.seed import AccountSafetyError  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        # MS-D131: no migration here; the schema must already be at this release's revision (python -m app.migrate).
        start_runtime("api")
    except AccountSafetyError as exc:
        # Same contract as an unsafe setting: print only the explanation and exit with code 1 (MS-D52, RC-A, RC-B).
        # os._exit because uvicorn turns any exception or SystemExit in lifespan into a traceback and exit 3.
        print(str(exc), file=sys.stderr, flush=True)
        os._exit(1)
    yield
    await provider_client.close()


# M1 slice S2 (MS-D122): outside development the interactive documentation and the OpenAPI document are not
# served, so nobody can list every path and schema without signing in. Development keeps them.
API_DOCS_ENABLED = not settings.is_production_like

app = FastAPI(
    title="LLM FinOps V1.1",
    version="1.1.0",
    docs_url="/docs" if API_DOCS_ENABLED else None,
    redoc_url="/redoc" if API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if API_DOCS_ENABLED else None,
    lifespan=lifespan,
)


def _openapi_without_submitted_values() -> dict:
    """The generated document, except that validation errors do not list "input": request_validation_error below
    never returns the submitted value (round 4, R9-5), so the document must not promise it (FastAPI 0.168)."""
    if app.openapi_schema is None:
        schema = FastAPI.openapi(app)
        validation_error = schema.get("components", {}).get("schemas", {}).get("ValidationError", {})
        validation_error.get("properties", {}).pop("input", None)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _openapi_without_submitted_values

# M1 slice S2 (MS-D19): audit records written during a request get the client address.
app.add_middleware(RequestClientAddressMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    # The frontend sends a Bearer token, not cookies, so credentials are never needed.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


register_reference_error_handler(app)  # MS-D142: tenant foreign key violations are 400, not 500


@app.exception_handler(RequestValidationError)
async def request_validation_error(_: Request, exc: RequestValidationError) -> Response:
    """The same 422 body as FastAPI's own handler ({"detail": [{"type", "loc", "msg", ...}]}) without the submitted
    value (round 4, R9-5): FastAPI echoes it as "input", which put a submitted password into the response, and a lone
    surrogate in it made the response fail to encode (HTTP 500, with the password in the logged traceback). The body
    is written as ASCII JSON, so no submitted character can make it fail."""
    errors = [{key: value for key, value in error.items() if key != "input"} for error in exc.errors()]
    body = json.dumps({"detail": jsonable_encoder(errors)}, ensure_ascii=True, default=str)
    return Response(content=body, status_code=422, media_type="application/json")


@app.get("/healthz", tags=["health"])
def healthz() -> dict:
    return {"status": "ok", "app": settings.app_name, "env": settings.app_env}


@app.get("/", tags=["health"])
def root() -> dict:
    body = {"message": "LLM FinOps API is running", "healthz": "/healthz", "frontend": "http://localhost:5173"}
    if API_DOCS_ENABLED:
        body["docs"] = "/docs"
    return body


app.include_router(auth_router)
app.include_router(my_router)
app.include_router(dashboard_router)
app.include_router(users_router)
app.include_router(departments_router)
app.include_router(projects_router)
app.include_router(api_keys_router)
app.include_router(ai_accounts_router)
app.include_router(asset_contracts_router)
app.include_router(models_router)
app.include_router(usage_router)
app.include_router(resource_usage_events_router)
app.include_router(usage_purposes_router)
app.include_router(work_outputs_router)
app.include_router(costs_router)
app.include_router(resource_limits_router)
app.include_router(analytics_router)
app.include_router(approvals_router)
app.include_router(exports_router)
app.include_router(gateway_router)
app.include_router(ops_router)
app.include_router(lava_router)
app.include_router(assistant_router)
