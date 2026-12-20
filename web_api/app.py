import os
import subprocess
import sys
import uuid
from datetime import date, datetime
from typing import Literal, Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from scan_service import db, market_repo, position_repo, store


SHANGHAI = ZoneInfo("Asia/Shanghai")

db.load_dotenv_if_present()

app = FastAPI(title="主板实盘信号系统 API", version="2.0")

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


def _spawn_scan_process(cmd):
    return subprocess.Popen(
        cmd,
        cwd=str(db.PROJECT_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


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


@app.get("/api/v1/runs/latest")
def latest():
    return store.get_latest(get_db_engine())


@app.get("/api/v1/runs/dates")
def dates():
    return {"dates": store.get_dates(get_db_engine())}


@app.get("/api/v1/runs")
def runs(execution_date: date = Query(...)):
    return {"runs": store.get_runs_for_date(get_db_engine(), execution_date.isoformat())}


@app.get("/api/v1/runs/{run_id}")
def run_detail(run_id: str):
    result = store.get_run(get_db_engine(), run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    return result


@app.delete("/api/v1/runs/{run_id}")
def delete_run(run_id: str):
    engine = get_db_engine()
    existing = store.get_run(engine, run_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    if existing.get("status") == "running":
        raise HTTPException(status_code=409, detail="无法删除正在运行的批次，请等待任务结束")
    store.delete_run(engine, run_id)
    return {"deleted": True, "run_id": run_id}


@app.get("/api/v1/market/breadth")
def market_breadth(days: int = Query(60, ge=5, le=180)):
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
def export_run(run_id: str, kind: Literal["buy", "sell"] = Query("buy")):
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
def active_scan():
    return {"active": store.get_active_run(get_db_engine())}


@app.post("/api/v1/scans/trigger", status_code=202)
def trigger_scan(payload: ScanTriggerRequest = ScanTriggerRequest()):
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
def list_positions(status: Literal["open", "closed", "all"] = Query("open")):
    return {"positions": position_repo.list_positions(get_db_engine(), status=status, include_quotes=True)}


@app.post("/api/v1/positions", status_code=201)
def create_position(payload: PositionCreate):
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
def update_position(position_id: int, payload: PositionUpdate):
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
def delete_position(position_id: int):
    deleted = position_repo.delete_position(get_db_engine(), position_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="持仓记录不存在")
    return {"deleted": True, "id": position_id}
