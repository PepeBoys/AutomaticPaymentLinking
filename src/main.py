import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.cors import CORSMiddleware

from src.apps.cashin.api import router as cashin_router
from src.apps.cashin.exception_handlers import (
    EXCEPTION_HANDLERS as CASHIN_EXCEPTION_HANDLERS,
)
from src.apps.customerorder.api import router as customerorder_router
from src.apps.customerorder.exception_handlers import (
    EXCEPTION_HANDLERS as CUSTOMERORDER_EXCEPTION_HANDLERS,
)
from src.apps.document_items.api import router as document_items_router
from src.apps.expense_sync.api import router as expense_sync_router
from src.apps.hooks.api import router as hooks_router
from src.apps.hooks.exception_handlers import (
    EXCEPTION_HANDLERS as HOOKS_EXCEPTION_HANDLERS,
)
from src.apps.acquiring.api import router as acquiring_router
from src.apps.income_sync.api import router as income_sync_router
from src.apps.money_transfer.api import router as money_transfer_router
from src.apps.ms_auth.api import router as ms_auth_router
from src.apps.paymentin.api import router as paymentin_router
from src.apps.tariffs.api import router as tariffs_router
from src.apps.paymentin.exception_handlers import (
    EXCEPTION_HANDLERS as PAYMENTIN_EXCEPTION_HANDLERS,
)
from src.apps.vendor_api.api import router as vendor_api_router
from src.apps.vendor_api.middleware import AppUidAccountMiddleware
from src.core.config import settings
from src.core.database import init_db
from src.core.logging_config import setup_logging

Path("logs").mkdir(exist_ok=True)

setup_logging()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="МС: Автоматическая привязка платежей",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(AppUidAccountMiddleware)

if settings.api_rate_limit > 0:
    rate_limit_window = 60
    rate_limit_counters: dict[str, tuple[float, int]] = {}

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):
        client_host = request.client.host if request.client else "unknown"
        now = time.time()
        window_start, count = rate_limit_counters.get(client_host, (now, 0))

        if now - window_start >= rate_limit_window:
            window_start, count = now, 0

        count += 1
        rate_limit_counters[client_host] = (window_start, count)

        if count > settings.api_rate_limit:
            return PlainTextResponse("Rate limit exceeded", status_code=429)

        return await call_next(request)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
):
    """Логирует тело отклонённого запроса (диагностика 422 от вебхуков МС).

    Для вебхуков МойСклад пишем сырое тело, чтобы видеть, какое поле не прошло
    валидацию (МС повторяет такие доставки — без тела причину не установить).
    Ответ остаётся стандартным 422, поведение эндпоинтов не меняется.
    """
    path = request.url.path
    if "/hooks/" in path:
        body = await request.body()
        logger.warning(
            "422 на %s %s: errors=%s; raw_body=%s",
            request.method,
            path,
            exc.errors(),
            body.decode("utf-8", errors="replace"),
        )
    else:
        logger.warning("422 на %s %s: errors=%s", request.method, path, exc.errors())

    return JSONResponse(
        status_code=422, content={"detail": jsonable_encoder(exc.errors())}
    )


for exc_class, handler in HOOKS_EXCEPTION_HANDLERS.items():
    app.add_exception_handler(exc_class, handler)

for exc_class, handler in CUSTOMERORDER_EXCEPTION_HANDLERS.items():
    app.add_exception_handler(exc_class, handler)

for exc_class, handler in CASHIN_EXCEPTION_HANDLERS.items():
    app.add_exception_handler(exc_class, handler)

for exc_class, handler in PAYMENTIN_EXCEPTION_HANDLERS.items():
    app.add_exception_handler(exc_class, handler)

app.mount("/static", StaticFiles(directory="src/static"), name="static")

templates = Jinja2Templates(directory="src/templates")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    context = {
        "request": request,
        "page_title": "Автоматическая привязка платежей",
        "account_id": getattr(request.state, "ms_account_id", None),
    }
    return templates.TemplateResponse("index.html", context)


app.include_router(ms_auth_router, prefix="/api/auth/ms", tags=["ms_auth"])
app.include_router(vendor_api_router, prefix="/api", tags=["vendor_api"])
app.include_router(hooks_router, prefix="/api/hooks", tags=["hooks"])
app.include_router(customerorder_router, prefix="/api/customerorder", tags=["customerorder"])
app.include_router(cashin_router, prefix="/api/cashin", tags=["cashin"])
app.include_router(paymentin_router, prefix="/api/paymentin", tags=["paymentin"])
app.include_router(
    expense_sync_router, prefix="/api/expense-sync", tags=["expense_sync"]
)
app.include_router(income_sync_router, prefix="/api/income-sync", tags=["income_sync"])
app.include_router(
    document_items_router, prefix="/api/document-items", tags=["document_items"]
)
app.include_router(tariffs_router, prefix="/api/tariff", tags=["tariffs"])
app.include_router(acquiring_router, prefix="/api/acquiring", tags=["acquiring"])
app.include_router(money_transfer_router)
