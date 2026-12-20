import os
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import date, datetime
from typing import Literal, Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text

from scan_service import auth_repo, db, market_repo, position_repo, store


SHANGHAI = ZoneInfo("Asia/Shanghai")
SESSION_COOKIE_NAME = "mbs_session"
SESSION_MAX_AGE = auth_repo.SESSION_TTL_DAYS * 24 * 3600
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 10

_login_fail_lock = threading.Lock()
_login_failures: dict[str, deque[float]] = defaultdict(deque)

db.load_dotenv_if_present()

app = FastAPI(title="主板实盘信号系统 API", version="2.1")

_cors_raw = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
_cors_origins = [origin.strip() for origin in _cors_raw.split(",") if origin.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def get_db_engine():
    return db.get_engine()


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


def _client_key(request: Request, username: str) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    host = forwarded or (request.client.host if request.client else "unknown")
    return f"{host}:{username.strip().lower()}"


def _check_rate_limit(key: str):
    now_ts = time.monotonic()
    with _login_fail_lock:
        q = _login_failures[key]
        while q and now_ts - q[0] > LOGIN_WINDOW_SECONDS:
            q.popleft()
        if len(q) >= LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="登录失败次数过多，请 5 分钟后再试")


def _record_login_failure(key: str):
    now_ts = time.monotonic()
    with _login_fail_lock:
        _login_failures[key].append(now_ts)


def _clear_login_failures(key: str):
    with _login_fail_lock:
        _login_failures.pop(key, None)


def require_user(request: Request):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = auth_repo.get_user_by_session(get_db_engine(), token or "")
    if user is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def _spawn_scan_process(cmd):
    return subprocess.Popen(
        cmd,
        cwd=str(db.PROJECT_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class PositionCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    name: str = Field(default="", max_length=64)
    buy_date: date
    buy_price: float = Field(..., gt=0)
    shares: int = Field(default=0, ge=0)
    signal_regime: str = Field(default="", max_length=16)
    note: str = Field(default="", max_length=255)


class PositionUpdate(BaseModel):
    symbol: Optional[str] = Field(default=None, min_length=1, max_length=16)
    name: Optional[str] = Field(default=None, max_length=64)
    buy_date: Optional[date] = None
    buy_price: Optional[float] = Field(default=None, gt=0)
    shares: Optional[int] = Field(default=None, ge=0)
    signal_regime: Optional[str] = Field(default=None, max_length=16)
    note: Optional[str] = Field(default=None, max_length=255)
    status: Optional[Literal["open", "closed"]] = None


class ScanTriggerRequest(BaseModel):
    target_date: Optional[str] = None
    check_calendar: bool = False
    force: bool = True


@app.get("/api/v1/healthz")
def healthz():
    engine = get_db_engine()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "dialect": engine.dialect.name}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"数据库连接异常: {exc}") from exc


@app.post("/api/v1/auth/login")
def login(payload: LoginRequest, request: Request, response: Response):
    key = _client_key(request, payload.username)
    _check_rate_limit(key)
    engine = get_db_engine()
    user = auth_repo.authenticate_user(engine, payload.username, payload.password)
    if user is None:
        _record_login_failure(key)
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    _clear_login_failures(key)
    token = auth_repo.create_session(engine, user["id"])
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return {"authenticated": True, "user": user}


@app.get("/api/v1/auth/me")
def auth_me(request: Request):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = auth_repo.get_user_by_session(get_db_engine(), token or "")
    return {"authenticated": user is not None, "user": user}


@app.post("/api/v1/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        auth_repo.revoke_session(get_db_engine(), token)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"authenticated": False}


@app.post("/api/v1/auth/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user=Depends(require_user),
):
    token = request.cookies.get(SESSION_COOKIE_NAME) or ""
    try:
        auth_repo.change_password(
            get_db_engine(),
            current_user["id"],
            payload.old_password,
            payload.new_password,
            keep_token=token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"updated": True}


@app.get("/api/v1/runs/latest")
def latest(_user=Depends(require_user)):
    return store.get_latest(get_db_engine())


@app.get("/api/v1/runs/dates")
def dates(_user=Depends(require_user)):
    return {"dates": store.get_dates(get_db_engine())}


@app.get("/api/v1/runs")
def runs(execution_date: date = Query(...), _user=Depends(require_user)):
    return {"runs": store.get_runs_for_date(get_db_engine(), execution_date.isoformat())}


@app.get("/api/v1/runs/{run_id}")
def run_detail(run_id: str, _user=Depends(require_user)):
    result = store.get_run(get_db_engine(), run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    return result


@app.delete("/api/v1/runs/{run_id}")
def delete_run(run_id: str, _user=Depends(require_user)):
    engine = get_db_engine()
    existing = store.get_run(engine, run_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    if existing.get("status") == "running":
        raise HTTPException(status_code=409, detail="无法删除正在运行的批次，请等待任务结束")
    store.delete_run(engine, run_id)
    return {"deleted": True, "run_id": run_id}


@app.get("/api/v1/market/breadth")
def market_breadth(days: int = Query(60, ge=5, le=180), _user=Depends(require_user)):
    return {
        "days": days,
        "thresholds": {
            "strong_ma20": 0.55,
            "neutral_ma20": 0.35,
            "strong_ma60": 0.45,
            "neutral_ma60": 0.25,
        },
        "series": market_repo.compute_market_breadth_history(get_db_engine(), days=days),
    }


@app.get("/api/v1/runs/{run_id}/export")
def export_run(run_id: str, kind: Literal["buy", "sell"] = Query("buy"), _user=Depends(require_user)):
    content, filename = store.export_run_csv(get_db_engine(), run_id, kind=kind)
    if content is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    encoded = quote(filename)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded}"},
    )


@app.get("/api/v1/scans/active")
def active_scan(_user=Depends(require_user)):
    return {"active": store.get_active_run(get_db_engine())}


@app.post("/api/v1/scans/trigger", status_code=202)
def trigger_scan(payload: ScanTriggerRequest = ScanTriggerRequest(), _user=Depends(require_user)):
    engine = get_db_engine()
    active = store.get_active_run(engine)
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail=f"已有扫描任务运行中（{active['run_id']}），请等待当前任务完成。",
        )

    now_dt = datetime.now(SHANGHAI)
    execution_date = now_dt.date().isoformat()
    target_date_str = (payload.target_date or execution_date).replace("-", "")
    run_id = f"{now_dt:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"

    store.begin_run(
        engine,
        run_id,
        execution_date,
        target_date_str,
        now_dt.isoformat(),
        source="web_manual",
    )

    cmd = [
        sys.executable,
        "-m",
        "scan_service.job",
        "--db",
        db.resolve_database_url(),
        "--execution-date",
        execution_date,
        "--run-id",
        run_id,
        "--source",
        "web_manual",
        "--min-coverage",
        str(os.environ.get("SCAN_MIN_COVERAGE", "0.8")),
    ]
    if payload.target_date:
        cmd.extend(["--target-date", payload.target_date])
    if not payload.check_calendar:
        cmd.append("--no-calendar-check")
    if payload.force:
        cmd.append("--force")

    try:
        _spawn_scan_process(cmd)
    except Exception as exc:
        store.fail_run(engine, run_id, datetime.now(SHANGHAI).isoformat(), f"启动扫描进程失败: {exc}")
        raise HTTPException(status_code=500, detail=f"启动扫描进程失败: {exc}") from exc

    return {"run_id": run_id, "status": "running"}


@app.get("/api/v1/positions")
def list_positions(status: Literal["open", "closed", "all"] = Query("open"), _user=Depends(require_user)):
    return {"positions": position_repo.list_positions(get_db_engine(), status=status, include_quotes=True)}


@app.post("/api/v1/positions", status_code=201)
def create_position(payload: PositionCreate, _user=Depends(require_user)):
    try:
        item = position_repo.create_position(
            get_db_engine(),
            symbol=payload.symbol,
            name=payload.name,
            buy_date=payload.buy_date,
            buy_price=payload.buy_price,
            shares=payload.shares,
            signal_regime=payload.signal_regime,
            note=payload.note,
        )
        return item
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/v1/positions/{position_id}")
def update_position(position_id: int, payload: PositionUpdate, _user=Depends(require_user)):
    try:
        item = position_repo.update_position(
            get_db_engine(),
            position_id,
            payload.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="持仓记录不存在")
    return item


@app.delete("/api/v1/positions/{position_id}")
def delete_position(position_id: int, _user=Depends(require_user)):
    deleted = position_repo.delete_position(get_db_engine(), position_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="持仓记录不存在")
    return {"deleted": True, "id": position_id}
