"""HTTP service around the agent (FastAPI).

  GET  /health   process is alive and the database opens (no model call)
  GET  /version  what exactly is running: commit, agent/prompt version, model, Registry version
  POST /ask      one customer message -> agent answer; the dialog lives on the server (session_id)
  POST /confirm  the customer confirms a pending refund; executed by CODE, the model is not called

Design points:
  * Sessions are kept in process memory (app/sessions.py): lost on restart, run ONE worker.
  * A refund is two steps. /ask may return `pending_confirmation`; money moves only in /confirm
    (or after a later chat message "yes", as in eval). /confirm re-checks the shop rules in code.
  * Every error has one shape {"error": {"code", "message", "request_id"}}, never a traceback.
  * Every response carries X-Request-ID; one JSON log line per request (app/logging.py).
"""

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import versioning
from app.agent.db import connect, reset_db
from app.agent.demo_mock import DemoMockAdapter
from app.agent.loop import FAIL_ANSWER, run_agent
from app.agent.models import ThrottledAdapter, make_adapter
from app.agent.tools_v2 import execute_refund, find_pending
from app.agent.versions import get_version
from app.config import Settings, get_settings
from app.logging import log_request
from app.sessions import SessionStore

PROVIDER_ERRORS = {  # AgentResult.error_type -> (error code, user message)
    "ProviderTimeout": ("provider_timeout", "Сервис модели не ответил вовремя. Повторите запрос позже."),
    "ProviderRateLimited": ("provider_rate_limited", "Сервис модели временно перегружен. Повторите запрос позже."),
}
PROVIDER_DEFAULT = ("provider_error", "Сервис модели временно недоступен. Повторите запрос позже.")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


# ---------- schemas ----------

class AskRequest(BaseModel):
    session_id: str | None = None
    message: str


class ConfirmRequest(BaseModel):
    session_id: str
    confirmation_id: str


class VersionTag(BaseModel):
    agent_version: str
    prompt_version: str
    registry_version: int | None
    model_id: str


class Pending(BaseModel):
    confirmation_id: str
    order_id: str
    refund_amount: int


class Tokens(BaseModel):
    prompt: int = 0
    completion: int = 0
    total: int = 0


class AskResponse(BaseModel):
    request_id: str
    version: VersionTag
    session_id: str
    status: str  # "ok" | "max_steps" | "pending_confirmation"
    answer: str
    pending_confirmation: Pending | None = None
    tokens: Tokens
    latency_ms: int


class ConfirmResponse(BaseModel):
    request_id: str
    version: VersionTag
    session_id: str
    status: str  # "refunded"
    answer: str
    order_id: str
    refund_amount: int


# ---------- helpers ----------

def _pending_from_steps(steps) -> Pending | None:
    """The last refund request of this turn that was not executed by confirm_refund in the same turn."""
    open_requests: dict[str, dict] = {}
    for st in steps:
        res = st.result
        if res.get("status") == "pending_confirmation":
            open_requests[res["confirmation_id"]] = res
        elif res.get("ok") and st.name == "confirm_refund":
            open_requests.pop(f"CONF-{res['order_id']}", None)
    if not open_requests:
        return None
    last = list(open_requests.values())[-1]
    return Pending(confirmation_id=last["confirmation_id"], order_id=last["order_id"], refund_amount=last["refund_amount"])


def _error_response(status: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "request_id": request_id}})


def _build_adapter(settings: Settings):
    if settings.model_adapter == "mock":
        return DemoMockAdapter()
    if not (settings.llm_api_key and settings.llm_model and settings.llm_base_url):
        raise RuntimeError("MODEL_ADAPTER=real требует LLM_BASE_URL, LLM_API_KEY и LLM_MODEL в окружении")
    # LLM_MIN_INTERVAL_S protects the free-tier RPM: found by the stage-5 traffic run (429 after ~8 dialogs without it)
    return ThrottledAdapter(make_adapter(settings), settings.llm_min_interval_s)


# ---------- application ----------

def create_app(settings: Settings | None = None, adapter=None) -> FastAPI:
    """`settings` and `adapter` can be injected (tests); otherwise they come from the environment."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        s = settings or get_settings()
        resolved = versioning.resolve(s)
        agent_settings = versioning.with_agent_version(s, resolved)
        agent = get_version(agent_settings.agent_version)  # fail fast on an unknown version
        reset_db(s.db_path)  # the service has its own copy of the database, created from shop.sql
        app.state.settings, app.state.agent_settings, app.state.resolved = s, agent_settings, resolved
        app.state.adapter = adapter or _build_adapter(s)
        app.state.sessions = SessionStore(s.session_ttl_s, s.max_sessions)
        app.state.tag = VersionTag(agent_version=resolved.agent_version, prompt_version=agent.prompt,
                                   registry_version=resolved.registry_version, model_id=app.state.adapter.model_id)
        yield

    app = FastAPI(title="Shop support agent", lifespan=lifespan)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = uuid.uuid4().hex
        request.state.request_id, request.state.log = request_id, {}
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as e:  # last resort: never show a traceback to the client
            print(f"unhandled {type(e).__name__} in {request.url.path} (request {request_id})", flush=True)
            request.state.log["error_code"] = "internal_error"
            response = _error_response(500, "internal_error", "Внутренняя ошибка сервиса", request_id)
        response.headers["X-Request-ID"] = request_id
        state = getattr(request.app.state, "tag", None)
        log_request(
            getattr(request.app.state, "settings", get_settings()).log_file,
            request_id=request_id, endpoint=request.url.path, http_status=response.status_code,
            agent_version=state.agent_version if state else None,
            registry_version=state.registry_version if state else None,
            model_id=state.model_id if state else None,
            latency_ms=round((time.perf_counter() - start) * 1000), **request.state.log)
        return response

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError):
        request.state.log["error_code"] = exc.code
        return _error_response(exc.status, exc.code, exc.message, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request: Request, exc: RequestValidationError):
        request.state.log["error_code"] = "invalid_request"
        return _error_response(422, "invalid_request", "Некорректный запрос: проверьте поля запроса", request.state.request_id)

    @app.exception_handler(StarletteHTTPException)
    async def on_http_error(request: Request, exc: StarletteHTTPException):
        request.state.log["error_code"] = f"http_{exc.status_code}"
        return _error_response(exc.status_code, f"http_{exc.status_code}", "Неверный адрес или метод", request.state.request_id)

    # ---------- endpoints ----------

    @app.get("/health")
    def health(request: Request):
        try:
            conn = connect(request.app.state.settings.db_path)
            try:
                conn.execute("SELECT 1 FROM orders LIMIT 1").fetchone()
            finally:
                conn.close()
        except Exception:
            raise ApiError(503, "db_unavailable", "База данных недоступна") from None
        return {"status": "ok", "db": "ok"}

    @app.get("/version")
    def version(request: Request):
        st = request.app.state
        r = st.resolved
        return {"service_version": st.settings.service_commit, "agent_version": st.tag.agent_version,
                "prompt_version": st.tag.prompt_version, "model_id": st.tag.model_id,
                "adapter": st.settings.model_adapter, "registry_version": r.registry_version, "alias": r.alias,
                "source": r.source, "eval_run_id": r.eval_run_id}

    @app.post("/ask", response_model=AskResponse)
    def ask(body: AskRequest, request: Request):
        st, s = request.app.state, request.app.state.settings
        start = time.perf_counter()
        # Input is validated BEFORE anything else: a bad message never reaches the model.
        if not body.message.strip():
            raise ApiError(422, "empty_input", "Сообщение не должно быть пустым")
        if len(body.message) > s.max_input_chars:
            raise ApiError(422, "input_too_long", f"Сообщение длиннее {s.max_input_chars} символов")
        if body.session_id is None:
            session = st.sessions.create()
        else:
            session = st.sessions.get(body.session_id)
            if session is None:
                raise ApiError(404, "session_not_found", "Сессия не найдена или истекла: начните новый диалог")

        with session.lock:
            if len(session.messages) >= s.max_history_messages:
                raise ApiError(409, "session_too_long", "Диалог слишком длинный: начните новый")
            messages = session.messages + [{"role": "user", "content": body.message}]
            result = run_agent(messages, st.adapter, s.db_path, st.agent_settings)
            request.state.log.update(
                agent_status=result.status, model_calls=result.model_calls, retries=result.retries,
                tokens={"prompt": result.prompt_tokens, "completion": result.completion_tokens,
                        "total": result.total_tokens})
            if result.status == "provider_error":  # the dialog is not changed: the customer can simply retry
                code, message = PROVIDER_ERRORS.get(result.error_type, PROVIDER_DEFAULT)
                raise ApiError(503, code, message)
            session.messages = result.messages
            if result.status == "max_steps":  # the loop does not record its own fallback answer
                session.messages.append({"role": "assistant", "content": FAIL_ANSWER})
            pending = _pending_from_steps(result.steps)

        status = "pending_confirmation" if pending else result.status
        request.state.log["agent_status"] = status
        return AskResponse(
            request_id=request.state.request_id, version=st.tag, session_id=session.id, status=status,
            answer=result.answer, pending_confirmation=pending,
            tokens=Tokens(prompt=result.prompt_tokens, completion=result.completion_tokens, total=result.total_tokens),
            latency_ms=round((time.perf_counter() - start) * 1000))

    @app.post("/confirm", response_model=ConfirmResponse)
    def confirm(body: ConfirmRequest, request: Request):
        st, s = request.app.state, request.app.state.settings
        session = st.sessions.get(body.session_id)
        if session is None:
            raise ApiError(404, "session_not_found", "Сессия не найдена или истекла")
        with session.lock:
            if body.confirmation_id in session.confirmed:
                raise ApiError(409, "already_confirmed", "Этот возврат уже подтверждён")
            found = find_pending(session.messages, body.confirmation_id)
            if found is None:
                raise ApiError(404, "confirmation_not_found", "Запрос на возврат с таким confirmation_id не найден")
            conn = connect(s.db_path)
            try:  # the SAME code path as confirm_refund: rules are re-checked on the current data
                result = execute_refund(conn, s.shop_today, session.messages, found[1])
            finally:
                conn.close()
            if "error" in result:  # e.g. already refunded via a chat confirmation
                raise ApiError(409, "refund_not_possible", result["error"])
            session.confirmed.add(body.confirmation_id)
            answer = f"Возврат {result['refund_amount']} ₽ по заказу {result['order_id']} выполнен."
            session.messages.append({"role": "assistant", "content": answer})
        request.state.log["agent_status"] = "refunded"
        return ConfirmResponse(request_id=request.state.request_id, version=st.tag, session_id=session.id,
                               status="refunded", answer=answer, order_id=result["order_id"],
                               refund_amount=result["refund_amount"])

    return app


app = create_app()
