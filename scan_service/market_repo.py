from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, select

from scan_service.db import benchmark_daily_bars, stock_daily_bars, stock_meta, upsert_rows


SHANGHAI = ZoneInfo("Asia/Shanghai")


def _clean_float(value):
    if value is None or pd.isna(value):
        return None
    f = float(value)
    return None if np.isnan(f) or np.isinf(f) else f


def upsert_stock_meta(engine, pool, board="MAIN"):
    if not pool:
        return
    now_iso = datetime.now(SHANGHAI).isoformat()
    rows = [
        {"symbol": str(code).zfill(6), "name": str(name), "board": board, "updated_at": now_iso}
        for code, name in pool.items()
    ]
    with engine.begin() as conn:
        upsert_rows(conn, stock_meta, rows, ["name", "board", "updated_at"])


def get_latest_stock_dates(engine):
    """一次性查询每只股票在库中已缓存的最新交易日，减少逐股查询开销。"""
    stmt = select(stock_daily_bars.c.symbol, func.max(stock_daily_bars.c.trade_date)).group_by(
        stock_daily_bars.c.symbol
    )
    with engine.connect() as conn:
        return {row[0]: pd.Timestamp(row[1]) for row in conn.execute(stmt) if row[1] is not None}


def load_stock_bars(engine, symbol, *, start_date=None, end_date=None):
    symbol = str(symbol).zfill(6)
    stmt = select(
        stock_daily_bars.c.trade_date,
        stock_daily_bars.c.open,
        stock_daily_bars.c.high,
        stock_daily_bars.c.low,
        stock_daily_bars.c.close,
        stock_daily_bars.c.volume,
        stock_daily_bars.c.amount,
        stock_daily_bars.c.outstanding_share,
        stock_daily_bars.c.turnover,
    ).where(stock_daily_bars.c.symbol == symbol)
    if start_date is not None:
        stmt = stmt.where(stock_daily_bars.c.trade_date >= pd.to_datetime(start_date).date())
    if end_date is not None:
        stmt = stmt.where(stock_daily_bars.c.trade_date <= pd.to_datetime(end_date).date())
    stmt = stmt.order_by(stock_daily_bars.c.trade_date.asc())

    with engine.connect() as conn:
        rows = conn.execute(stmt).fetchall()
    if not rows:
        return None
    df = pd.DataFrame(
        rows,
        columns=["日期", "开盘", "最高", "最低", "收盘", "成交量", "amount", "outstanding_share", "turnover"],
    )
    df["日期"] = pd.to_datetime(df["日期"])
    df.set_index("日期", inplace=True)
    return df


def _df_to_stock_rows(symbol, df):
    symbol = str(symbol).zfill(6)
    rows = []
    for dt, row in df.iterrows():
        o = _clean_float(row.get("开盘"))
        h = _clean_float(row.get("最高"))
        l = _clean_float(row.get("最低"))
        c = _clean_float(row.get("收盘"))
        v = _clean_float(row.get("成交量"))
        if None in (o, h, l, c, v):
            continue
        rows.append(
            {
                "symbol": symbol,
                "trade_date": pd.Timestamp(dt).date(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
                "amount": _clean_float(row.get("amount")),
                "outstanding_share": _clean_float(row.get("outstanding_share")),
                "turnover": _clean_float(row.get("turnover")),
            }
        )
    return rows


def save_stock_bars(engine, symbol, df, *, replace_all=False):
    symbol = str(symbol).zfill(6)
    rows = _df_to_stock_rows(symbol, df)
    if not rows:
        return 0
    update_cols = ["open", "high", "low", "close", "volume", "amount", "outstanding_share", "turnover"]
    with engine.begin() as conn:
        if replace_all:
            conn.execute(delete(stock_daily_bars).where(stock_daily_bars.c.symbol == symbol))
        upsert_rows(conn, stock_daily_bars, rows, update_cols)
    return len(rows)


def load_benchmark_bars(engine, symbol="sh000300", *, end_date=None):
    stmt = select(
        benchmark_daily_bars.c.trade_date,
        benchmark_daily_bars.c.open,
        benchmark_daily_bars.c.high,
        benchmark_daily_bars.c.low,
        benchmark_daily_bars.c.close,
        benchmark_daily_bars.c.volume,
    ).where(benchmark_daily_bars.c.symbol == symbol)
    if end_date is not None:
        stmt = stmt.where(benchmark_daily_bars.c.trade_date <= pd.to_datetime(end_date).date())
    stmt = stmt.order_by(benchmark_daily_bars.c.trade_date.asc())

    with engine.connect() as conn:
        rows = conn.execute(stmt).fetchall()
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["日期", "open", "high", "low", "收盘", "volume"])
    df["日期"] = pd.to_datetime(df["日期"])
    df.set_index("日期", inplace=True)
    return df


def save_benchmark_bars(engine, df, symbol="sh000300"):
    if df is None or df.empty:
        return 0
    rows = []
    for dt, row in df.iterrows():
        c = _clean_float(row.get("收盘"))
        if c is None:
            continue
        rows.append(
            {
                "symbol": symbol,
                "trade_date": pd.Timestamp(dt).date(),
                "open": _clean_float(row.get("open", row.get("开盘"))),
                "high": _clean_float(row.get("high", row.get("最高"))),
                "low": _clean_float(row.get("low", row.get("最低"))),
                "close": c,
                "volume": _clean_float(row.get("volume", row.get("成交量"))),
            }
        )
    if not rows:
        return 0
    with engine.begin() as conn:
        upsert_rows(conn, benchmark_daily_bars, rows, ["open", "high", "low", "close", "volume"])
    return len(rows)
