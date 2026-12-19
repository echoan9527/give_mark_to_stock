import argparse
import fcntl
import sys
import traceback
import uuid
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import today_buy_signal_main as scanner
from scan_service import store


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
    db_path="data/scan_runs.sqlite3",
    execution_date=None,
    target_date=None,
    check_calendar=True,
    min_coverage=0.8,
    force=False,
    strict_positions=False,
):
    executed = date.fromisoformat(execution_date) if execution_date else now().date()
    db_path = Path(db_path)
    lock_path = db_path.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("已有扫描任务运行中") from exc

        calendar = trade_dates() if check_calendar else None
        if check_calendar and executed not in calendar:
            print(f"{executed} 非交易日，跳过")
            return None
        target, expected = resolve_run_dates(executed, calendar, target_date, check_calendar)

        run_id = f"{now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
        log_path = db_path.parent / "logs" / f"{run_id}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        conn = store.connect(db_path)
        store.begin_run(conn, run_id, executed.isoformat(), target, now().isoformat(), log_path, source="scheduled_scan")
        try:
            existing = store.get_success_for_signal_date(conn, parse_day(target).isoformat())
            if existing and not force:
                reason = f"信号日 {existing['signal_date']} 已有成功批次 {existing['run_id']}，跳过重复扫描。"
                store.skip_run(conn, run_id, now().isoformat(), reason)
                log_path.write_text(reason + "\n", encoding="utf-8")
                print(f"扫描跳过：{reason}")
                return run_id

            with log_path.open("w", encoding="utf-8", buffering=1) as log:
                with redirect_stdout(log), redirect_stderr(log):
                    result = scanner.run_scan(target, publish=False, run_stamp=run_id)
                    warnings = validate(
                        result,
                        expected,
                        min_coverage=min_coverage,
                        strict_positions=strict_positions,
                    )
                    warning_text = ("警告：" + "；".join(warnings)) if warnings else None
                    if warning_text:
                        print(f"[!] {warning_text}")
                    store.publish_run(conn, run_id, now().isoformat(), result, warning=warning_text)
                    try:
                        scanner.publish_latest(result.output_paths)
                    except OSError:
                        traceback.print_exc()
                    print(f"批次 {run_id} 已归档；信号日 {result.signal_date.date()}")
            print(f"扫描成功：{run_id}，日志 {log_path}")
            return run_id
        except BaseException as exc:
            store.fail_run(conn, run_id, now().isoformat(), exc)
            with log_path.open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
            raise
        finally:
            conn.close()


def main():
    parser = argparse.ArgumentParser(description="主板扫描独立归档任务")
    parser.add_argument("--db", default="data/scan_runs.sqlite3")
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
        )
    except Exception as exc:
        print(f"扫描失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
