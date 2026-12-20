import argparse
import sys
import traceback
import uuid
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import today_buy_signal_main as scanner
from scan_service import db, store


SHANGHAI = ZoneInfo("Asia/Shanghai")


def now():
    return datetime.now(SHANGHAI)


def trade_dates():
    dates = scanner.bt.ak.tool_trade_date_hist_sina()["trade_date"]
    return {pd.Timestamp(day).date() for day in dates}


def parse_day(value):
    text = str(value)
    fmt = "%Y%m%d" if text.isdigit() and len(text) == 8 else None
    return pd.to_datetime(text, format=fmt).date()


def validate(result, expected_date=None, min_coverage=0.8, *, strict_positions=False):
    issues = []
    warnings = []
    if expected_date is not None and result.signal_date.date() != expected_date:
        issues.append(f"信号日 {result.signal_date.date()}，预期 {expected_date}")
    if expected_date is not None and (result.benchmark_date is None or result.benchmark_date.date() != expected_date):
        issues.append(f"基准日期 {result.benchmark_date}，预期 {expected_date}")
    if result.pool_count == 0 or result.active_count / result.pool_count < min_coverage:
        issues.append(f"可用股票覆盖不足: {result.active_count}/{result.pool_count}")
    if result.pool_count == 0 or result.signal_day_count / result.pool_count < min_coverage:
        issues.append(f"信号日股票覆盖不足: {result.signal_day_count}/{result.pool_count}")
    if not result.sells.empty and "操作建议" in result.sells.columns:
        bad_sells = result.sells[result.sells["操作建议"].isin(["检查行情数据", "检查持仓数据"])]
        if not bad_sells.empty:
            codes = "、".join(str(c) for c in bad_sells.get("代码", []).tolist() if str(c).strip())
            msg = f"持仓检查存在无法判断的记录（{codes or len(bad_sells)}），请人工核查"
            if strict_positions:
                issues.append(msg)
            else:
                warnings.append(msg)
    if issues:
        raise ValueError("扫描结果未通过校验：" + "；".join(issues))
    return warnings


def resolve_run_dates(executed, calendar=None, target_date=None, check_calendar=True):
    if target_date:
        target = parse_day(target_date)
    elif check_calendar:
        previous_days = [day for day in calendar if day < executed] if calendar else []
        if not previous_days:
            raise RuntimeError("交易日历缺少上一个交易日，拒绝发布")
        target = max(previous_days)
    else:
        target = executed

    expected = target if check_calendar else None
    return target.strftime("%Y%m%d"), expected


def run_job(
    db_url=None,
    execution_date=None,
    target_date=None,
    check_calendar=True,
    min_coverage=0.8,
    force=False,
    strict_positions=False,
    source="scheduled_scan",
    run_id=None,
    write_files=False,
    log_file=None,
):
    executed = date.fromisoformat(execution_date) if execution_date else now().date()
    engine = db.get_engine(db_url)

    try:
        lock_cm = db.acquire_scan_lock(engine)
        lock_cm.__enter__()
    except Exception as exc:
        if run_id and store.run_exists(engine, run_id):
            store.fail_run(engine, run_id, now().isoformat(), exc)
        raise

    try:
        calendar = trade_dates() if check_calendar else None
        if check_calendar and executed not in calendar:
            reason = f"{executed} 非交易日，跳过"
            if run_id and store.run_exists(engine, run_id):
                store.skip_run(engine, run_id, now().isoformat(), reason)
            print(reason)
            return run_id
        target, expected = resolve_run_dates(executed, calendar, target_date, check_calendar)

        active_run_id = run_id or f"{now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
        if not store.run_exists(engine, active_run_id):
            store.begin_run(
                engine,
                active_run_id,
                executed.isoformat(),
                target,
                now().isoformat(),
                log_file or "",
                source=source,
            )

        try:
            existing = store.get_success_for_signal_date(engine, parse_day(target).isoformat())
            if existing and not force:
                reason = f"信号日 {existing['signal_date']} 已有成功批次 {existing['run_id']}，跳过重复扫描。"
                store.skip_run(engine, active_run_id, now().isoformat(), reason)
                print(f"扫描跳过：{reason}")
                return active_run_id

            def on_progress(done=None, total=None, valid=None, skipped=None, message=None):
                store.update_progress(
                    engine,
                    active_run_id,
                    done=done,
                    total=total,
                    valid=valid,
                    skipped=skipped,
                    message=message,
                )

            if log_file:
                log_path = Path(log_file)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                stream_cm = log_path.open("w", encoding="utf-8", buffering=1)
            else:
                stream_cm = nullcontext()

            with stream_cm as log_handle:
                redirect_cm = (
                    redirect_stdout(log_handle) if log_handle is not None else nullcontext()
                )
                redirect_err_cm = (
                    redirect_stderr(log_handle) if log_handle is not None else nullcontext()
                )
                with redirect_cm, redirect_err_cm:
                    result = scanner.run_scan(
                        target,
                        publish=False,
                        write_files=write_files,
                        run_stamp=active_run_id,
                        db_engine=engine,
                        progress_callback=on_progress,
                    )
                    on_progress(message="正在校验扫描结果并写入数据库...")
                    warnings = validate(
                        result,
                        expected,
                        min_coverage=min_coverage,
                        strict_positions=strict_positions,
                    )
                    warning_text = ("警告：" + "；".join(warnings)) if warnings else None
                    if warning_text:
                        print(f"[!] {warning_text}")
                    store.publish_run(engine, active_run_id, now().isoformat(), result, warning=warning_text)
                    if write_files and result.output_paths:
                        try:
                            scanner.publish_latest(result.output_paths)
                        except OSError:
                            traceback.print_exc()
                    print(f"批次 {active_run_id} 已入库归档；信号日 {result.signal_date.date()}")
            print(f"扫描成功：{active_run_id}")
            return active_run_id
        except BaseException as exc:
            store.fail_run(engine, active_run_id, now().isoformat(), exc)
            if log_file:
                with Path(log_file).open("a", encoding="utf-8") as log_handle:
                    traceback.print_exc(file=log_handle)
            else:
                traceback.print_exc()
            raise
    finally:
        lock_cm.__exit__(None, None, None)


def main():
    parser = argparse.ArgumentParser(description="主板扫描独立归档任务（MySQL / SQLAlchemy）")
    parser.add_argument("--db", default=None, help="数据库连接串（默认读取 DATABASE_URL）")
    parser.add_argument("--execution-date", help="YYYY-MM-DD；只供受控补跑使用")
    parser.add_argument("--target-date", help="YYYY-MM-DD 或 YYYYMMDD；默认取执行日的上一个交易日")
    parser.add_argument("--no-calendar-check", action="store_true", help="跳过交易日历和结果日期校验，仅用于本地联调")
    parser.add_argument("--min-coverage", type=float, default=0.8, help="发布前最低数据覆盖率")
    parser.add_argument("--force", action="store_true", help="即使该信号日已有成功批次，也强制重跑")
    parser.add_argument(
        "--strict-positions",
        action="store_true",
        help="持仓无法判断时直接判定整批失败，而不是带警告发布",
    )
    parser.add_argument("--source", default="scheduled_scan", help="任务来源标记")
    parser.add_argument("--run-id", default=None, help="复用预先创建的 run_id")
    parser.add_argument("--write-files", action="store_true", help="同时生成本地 CSV/HTML 文件（默认关闭）")
    parser.add_argument("--log-file", default=None, help="可选日志文件路径（默认直接输出到标准输出）")
    args = parser.parse_args()
    try:
        run_job(
            args.db,
            execution_date=args.execution_date,
            target_date=args.target_date,
            check_calendar=not args.no_calendar_check,
            min_coverage=args.min_coverage,
            force=args.force,
            strict_positions=args.strict_positions,
            source=args.source,
            run_id=args.run_id,
            write_files=args.write_files,
            log_file=args.log_file,
        )
    except Exception as exc:
        print(f"扫描失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
