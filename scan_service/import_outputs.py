import argparse
import re
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
from pandas.errors import EmptyDataError

from scan_service import store


SHANGHAI = ZoneInfo("Asia/Shanghai")
DIR_RE = re.compile(r"MAIN_(\d{8})_(\d{8}_\d{6}(?:_[0-9a-f]+)?)$")


def normalize_stock_code(value):
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def read_csv_or_empty(path):
    try:
        frame = pd.read_csv(path, encoding="utf-8-sig", dtype={"代码": str})
        if "代码" in frame.columns:
            frame["代码"] = frame["代码"].map(normalize_stock_code)
        return frame
    except EmptyDataError:
        return pd.DataFrame()


def pct_value(text):
    text = str(text).strip().replace("%", "")
    if not text:
        return None
    return float(text) / 100


def parse_summary(html_path):
    text = html_path.read_text(encoding="utf-8")
    summary = {}
    patterns = {
        "regime": r"市场环境：([^|<]+)",
        "ma20_ratio": r"MA20宽度：([^|<]+)",
        "ma60_ratio": r"MA60宽度：([^|<]+)",
        "stock_count": r"可用股票数：(\d+)",
        "max_holdings": r"当前环境最多持仓：(\d+)",
        "position_per_stock": r"建议单票仓位：([^|<]+)",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            summary[key] = match.group(1).strip()
    return {
        "market_state": {
            "ma20_ratio": pct_value(summary.get("ma20_ratio", "")),
            "ma60_ratio": pct_value(summary.get("ma60_ratio", "")),
        },
        "regime_controls": {
            "regime": summary.get("regime"),
            "max_holdings": int(summary["max_holdings"]) if "max_holdings" in summary else None,
            "position_per_stock": pct_value(summary.get("position_per_stock", "")),
        },
        "stock_count": int(summary["stock_count"]) if "stock_count" in summary else None,
    }


def output_files(output_dir):
    buy_files = sorted(output_dir.glob("Today_Buy_Signals_MAIN_*.csv"))
    sell_files = sorted(output_dir.glob("Today_Sell_Check_MAIN_*.csv"))
    buy_html = sorted(output_dir.glob("Today_Buy_Signals_MAIN_*.html"))
    sell_html = sorted(output_dir.glob("Today_Sell_Check_MAIN_*.html"))
    if not buy_files or not sell_files or not buy_html or not sell_html:
        raise FileNotFoundError(f"{output_dir} 缺少买入/卖出 CSV 或 HTML")
    return buy_files[-1], buy_html[-1], sell_files[-1], sell_html[-1]


DEFAULT_MIN_ACTIVE_STOCKS = 2000


def validate_imported_output(summary, buy_df, sell_df, signal_date, *, min_active_stocks=DEFAULT_MIN_ACTIVE_STOCKS):
    issues = []
    stock_count = summary.get("stock_count")
    if stock_count is None or stock_count < min_active_stocks:
        issues.append(f"可用股票数不足: {stock_count} < {min_active_stocks}")

    regime = (summary.get("regime_controls") or {}).get("regime")
    if not regime:
        issues.append("缺少市场环境摘要")

    market_state = summary.get("market_state") or {}
    ma20_ratio = market_state.get("ma20_ratio")
    ma60_ratio = market_state.get("ma60_ratio")
    if ma20_ratio is None or ma60_ratio is None:
        issues.append("缺少 MA20/MA60 市场宽度摘要")
    elif ma20_ratio <= 0 and ma60_ratio <= 0:
        issues.append("MA20/MA60 市场宽度均为 0%，疑似信号日行情缺失或异常")

    expected_signal_str = signal_date.strftime("%Y-%m-%d")
    if not buy_df.empty and "信号日" in buy_df.columns:
        signal_days = {str(v).strip() for v in buy_df["信号日"].dropna() if str(v).strip()}
        if signal_days and signal_days != {expected_signal_str}:
            issues.append(f"买入信号日 {sorted(signal_days)} 与目录日期 {expected_signal_str} 不一致")

    if not sell_df.empty and "操作建议" in sell_df.columns:
        if sell_df["操作建议"].isin(["检查行情数据", "检查持仓数据"]).any():
            issues.append("持仓检查存在无法判断的记录")

    if issues:
        raise ValueError("历史批次未通过导入校验：" + "；".join(issues))


def import_output_dir(conn, output_dir, replace=False, *, min_active_stocks=DEFAULT_MIN_ACTIVE_STOCKS):
    output_dir = Path(output_dir)
    match = DIR_RE.match(output_dir.name)
    if not match:
        raise ValueError(f"无法识别输出目录名: {output_dir.name}")

    signal_yyyymmdd, stamp = match.groups()
    run_id = f"import_{stamp}"
    exists = conn.execute("SELECT 1 FROM scan_runs WHERE run_id=?", (run_id,)).fetchone() is not None
    if exists and not replace:
        return run_id, "skipped"

    buy_csv, buy_html, sell_csv, sell_html = output_files(output_dir)
    buy_df = read_csv_or_empty(buy_csv)
    sell_df = read_csv_or_empty(sell_csv)
    summary = parse_summary(buy_html)
    signal_date = pd.Timestamp(signal_yyyymmdd)
    validate_imported_output(
        summary,
        buy_df,
        sell_df,
        signal_date,
        min_active_stocks=min_active_stocks,
    )

    if exists and replace:
        with conn:
            for table in ("buy_signals", "sell_checks", "position_snapshots"):
                conn.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
            conn.execute("DELETE FROM scan_runs WHERE run_id=?", (run_id,))

    started_at = datetime.strptime(stamp[:15], "%Y%m%d_%H%M%S").replace(tzinfo=SHANGHAI).isoformat()
    execution_date = started_at[:10]
    stock_count = summary["stock_count"]

    result = SimpleNamespace(
        signal_date=signal_date,
        benchmark_date=signal_date,
        output_paths=(str(output_dir), str(buy_csv), str(buy_html), str(sell_csv), str(sell_html)),
        pool_count=None,
        active_count=stock_count,
        signal_day_count=None,
        market_state=summary["market_state"],
        regime_controls=summary["regime_controls"],
        params={
            "source": "imported_live_outputs",
            "limitations": "仅从历史 CSV/HTML 导入；不含完整当时运行日志、股票池总数、信号日覆盖数及持仓原始快照。",
        },
        signals=buy_df,
        sells=sell_df,
        positions=pd.DataFrame(),
    )

    store.begin_run(conn, run_id, execution_date, signal_yyyymmdd, started_at, "", source="imported_outputs")
    store.publish_run(conn, run_id, started_at, result)
    return run_id, "imported"


def main():
    parser = argparse.ArgumentParser(description="导入已有 live_outputs 批次到 SQLite")
    parser.add_argument("paths", nargs="*", default=["live_outputs"], help="输出目录或 live_outputs 根目录")
    parser.add_argument("--db", default="data/scan_runs.sqlite3")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument(
        "--min-active-stocks",
        type=int,
        default=DEFAULT_MIN_ACTIVE_STOCKS,
        help="导入校验要求的最低可用股票数",
    )
    args = parser.parse_args()

    conn = store.connect(args.db)
    try:
        for raw_path in args.paths:
            path = Path(raw_path)
            dirs = sorted(p for p in path.iterdir() if p.is_dir()) if path.name == "live_outputs" else [path]
            for output_dir in dirs:
                try:
                    run_id, status = import_output_dir(
                        conn,
                        output_dir,
                        replace=args.replace,
                        min_active_stocks=args.min_active_stocks,
                    )
                    print(f"{status}: {run_id} <- {output_dir}")
                except Exception as exc:
                    print(f"skip: {output_dir} | {exc}", file=sys.stderr)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
