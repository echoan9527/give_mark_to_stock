import io
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import delete, desc, insert, select, update

from scan_service.db import (
    buy_signals,
    get_engine,
    position_snapshots,
    scan_runs,
    sell_checks,
)


SHANGHAI = ZoneInfo("Asia/Shanghai")


def connect(db=None):
    """返回 SQLAlchemy Engine（保留旧函数名以兼容现有调用方与测试）。"""
    return get_engine(db)


def begin_run(engine, run_id, execution_date, target_date, started_at, log_path="", source="scan"):
    with engine.begin() as conn:
        conn.execute(
            insert(scan_runs).values(
                run_id=run_id,
                execution_date=execution_date,
                target_date=target_date,
                started_at=started_at,
                status="running",
                log_path=str(log_path) if log_path else "",
                source=source,
                progress_done=0,
                progress_total=0,
                progress_valid=0,
                progress_skipped=0,
                progress_message="任务已启动，正在初始化...",
            )
        )


def update_progress(engine, run_id, *, done=None, total=None, valid=None, skipped=None, message=None):
    values = {}
    if done is not None:
        values["progress_done"] = int(done)
    if total is not None:
        values["progress_total"] = int(total)
    if valid is not None:
        values["progress_valid"] = int(valid)
    if skipped is not None:
        values["progress_skipped"] = int(skipped)
    if message is not None:
        values["progress_message"] = str(message)[:255]
    if not values:
        return
    with engine.begin() as conn:
        conn.execute(update(scan_runs).where(scan_runs.c.run_id == run_id).values(**values))


def fail_run(engine, run_id, finished_at, error):
    with engine.begin() as conn:
        conn.execute(
            update(scan_runs)
            .where(scan_runs.c.run_id == run_id)
            .values(
                status="failed",
                finished_at=finished_at,
                error=str(error)[:2000],
                progress_message="扫描失败",
            )
        )


def skip_run(engine, run_id, finished_at, reason):
    with engine.begin() as conn:
        conn.execute(
            update(scan_runs)
            .where(scan_runs.c.run_id == run_id)
            .values(
                status="skipped",
                finished_at=finished_at,
                error=str(reason)[:2000],
                progress_message=str(reason)[:255],
            )
        )


def delete_run(engine, run_id):
    with engine.begin() as conn:
        for table in (buy_signals, sell_checks, position_snapshots):
            conn.execute(delete(table).where(table.c.run_id == run_id))
        conn.execute(delete(scan_runs).where(scan_runs.c.run_id == run_id))


def run_exists(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(scan_runs.c.run_id).where(scan_runs.c.run_id == run_id)).fetchone() is not None


def get_success_for_signal_date(engine, signal_date):
    stmt = (
        select(scan_runs.c.run_id)
        .where(scan_runs.c.status == "succeeded", scan_runs.c.signal_date == signal_date)
        .order_by(desc(scan_runs.c.started_at), desc(scan_runs.c.run_id))
        .limit(1)
    )
    with engine.connect() as conn:
        row = conn.execute(stmt).fetchone()
    return get_run(engine, row[0]) if row else None


def get_active_run(engine):
    stmt = (
        select(scan_runs.c.run_id)
        .where(scan_runs.c.status == "running")
        .order_by(desc(scan_runs.c.started_at), desc(scan_runs.c.run_id))
        .limit(1)
    )
    with engine.connect() as conn:
        row = conn.execute(stmt).fetchone()
    return get_run(engine, row[0]) if row else None


def _records(frame):
    if frame is None or frame.empty:
        return []
    return json.loads(frame.to_json(orient="records", date_format="iso", force_ascii=False))


def _normalize_stock_code(value):
    if value is None:
        return value
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def _normalize_record(row):
    if "代码" in row:
        row["代码"] = _normalize_stock_code(row["代码"])
    return row


def publish_run(engine, run_id, finished_at, result, *, warning=None):
    buy_rows = []
    for i, row in enumerate(_records(result.signals)):
        norm = _normalize_record(row)
        score = norm.get("买入分数")
        buy_rows.append(
            {
                "run_id": run_id,
                "ordinal": i,
                "symbol": norm.get("代码"),
                "name": norm.get("名称"),
                "score": float(score) if score is not None and score != "" else None,
                "payload": json.dumps(norm, ensure_ascii=False),
            }
        )

    sell_rows = []
    for i, row in enumerate(_records(result.sells)):
        norm = _normalize_record(row)
        sell_rows.append(
            {
                "run_id": run_id,
                "ordinal": i,
                "symbol": norm.get("代码"),
                "action": norm.get("操作建议"),
                "trigger_reason": norm.get("触发原因"),
                "payload": json.dumps(norm, ensure_ascii=False),
            }
        )

    pos_rows = []
    for i, row in enumerate(_records(result.positions)):
        norm = _normalize_record(row)
        pos_rows.append(
            {
                "run_id": run_id,
                "ordinal": i,
                "symbol": norm.get("代码"),
                "payload": json.dumps(norm, ensure_ascii=False),
            }
        )

    report_dir = str(result.output_paths[0]) if result.output_paths and result.output_paths[0] else ""
    with engine.begin() as conn:
        if buy_rows:
            conn.execute(insert(buy_signals), buy_rows)
        if sell_rows:
            conn.execute(insert(sell_checks), sell_rows)
        if pos_rows:
            conn.execute(insert(position_snapshots), pos_rows)
        conn.execute(
            update(scan_runs)
            .where(scan_runs.c.run_id == run_id)
            .values(
                status="succeeded",
                finished_at=finished_at,
                error=str(warning)[:2000] if warning else None,
                signal_date=result.signal_date.strftime("%Y-%m-%d"),
                benchmark_date=result.benchmark_date.strftime("%Y-%m-%d") if result.benchmark_date is not None else None,
                report_dir=report_dir,
                pool_count=result.pool_count,
                active_count=result.active_count,
                signal_day_count=result.signal_day_count,
                progress_done=result.pool_count,
                progress_total=result.pool_count,
                progress_valid=result.active_count,
                progress_skipped=(result.pool_count - result.active_count)
                if result.pool_count is not None and result.active_count is not None
                else None,
                progress_message="扫描完成并已入库",
                market_state=json.dumps(result.market_state, ensure_ascii=False, default=str),
                regime_controls=json.dumps(result.regime_controls, ensure_ascii=False, default=str),
                params=json.dumps(result.params, ensure_ascii=False),
            )
        )


def get_run(engine, run_id):
    with engine.connect() as conn:
        row = conn.execute(select(scan_runs).where(scan_runs.c.run_id == run_id)).fetchone()
        if row is None:
            return None
        run = dict(row._mapping)
        for key in ("market_state", "regime_controls", "params"):
            run[key] = json.loads(run[key]) if run[key] else None
        if run["status"] == "succeeded":
            for key, table in (
                ("buy_signals", buy_signals),
                ("sell_checks", sell_checks),
                ("position_snapshots", position_snapshots),
            ):
                rows = conn.execute(
                    select(table.c.payload).where(table.c.run_id == run_id).order_by(table.c.ordinal.asc())
                ).fetchall()
                run[key] = [_normalize_record(json.loads(r[0])) for r in rows]
        return run


def _build_stale_notice(result_run, recent_run, server_date):
    if recent_run is not None and recent_run.get("status") == "running":
        if result_run is not None:
            return (
                f"扫描任务正在运行中，当前展示的是 {result_run['execution_date']} "
                f"的历史成功结果（信号日 {result_run.get('signal_date') or '-'}）。"
            )
        return "扫描任务正在运行中，当前尚无历史成功结果。"

    if (
        recent_run is not None
        and recent_run.get("status") == "failed"
        and (result_run is None or recent_run["run_id"] != result_run["run_id"])
    ):
        if result_run is not None:
            return (
                f"最近一次扫描（{recent_run['execution_date']}）执行失败，"
                f"当前展示的是 {result_run['execution_date']} 的最新成功结果"
                f"（信号日 {result_run.get('signal_date') or '-'}）。"
            )
        return f"最近一次扫描（{recent_run['execution_date']}）执行失败，尚无可用成功结果。"

    if result_run is not None and result_run["execution_date"] < server_date:
        return (
            f"当前展示的是 {result_run['execution_date']} 的历史归档结果"
            f"（信号日 {result_run.get('signal_date') or '-'}），今日（{server_date}）尚未产生新的成功批次。"
        )
    return None


def get_latest(engine, *, today=None):
    with engine.connect() as conn:
        latest = conn.execute(
            select(scan_runs.c.run_id)
            .where(scan_runs.c.status == "succeeded")
            .order_by(desc(scan_runs.c.started_at), desc(scan_runs.c.run_id))
            .limit(1)
        ).fetchone()
        recent = conn.execute(
            select(scan_runs.c.run_id)
            .order_by(desc(scan_runs.c.started_at), desc(scan_runs.c.run_id))
            .limit(1)
        ).fetchone()
    result_run = get_run(engine, latest[0]) if latest else None
    recent_run = get_run(engine, recent[0]) if recent else None
    server_date = today or datetime.now(SHANGHAI).date().isoformat()
    return {
        "result": result_run,
        "recent_run": recent_run,
        "server_date": server_date,
        "is_today_execution": bool(result_run and result_run["execution_date"] == server_date),
        "stale_notice": _build_stale_notice(result_run, recent_run, server_date),
    }


def get_dates(engine):
    stmt = (
        select(scan_runs.c.execution_date)
        .where(scan_runs.c.status == "succeeded")
        .distinct()
        .order_by(desc(scan_runs.c.execution_date))
    )
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(stmt)]


def get_runs_for_date(engine, execution_date):
    stmt = (
        select(scan_runs.c.run_id)
        .where(scan_runs.c.execution_date == execution_date)
        .order_by(desc(scan_runs.c.started_at), desc(scan_runs.c.run_id))
    )
    with engine.connect() as conn:
        run_ids = [row[0] for row in conn.execute(stmt)]
    return [get_run(engine, run_id) for run_id in run_ids]


def export_run_csv(engine, run_id, kind="buy"):
    run = get_run(engine, run_id)
    if run is None:
        return None, None
    key = "buy_signals" if kind == "buy" else "sell_checks"
    rows = run.get(key) or []
    frame = pd.DataFrame(rows)
    buf = io.StringIO()
    frame.to_csv(buf, index=False)
    signal_date = (run.get("signal_date") or run.get("execution_date") or "unknown").replace("-", "")
    prefix = "Buy_Signals" if kind == "buy" else "Sell_Checks"
    filename = f"{prefix}_MAIN_{signal_date}_{run_id}.csv"
    return ("\ufeff" + buf.getvalue()).encode("utf-8"), filename
