import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, select

from scan_service.db import benchmark_daily_bars, stock_daily_bars, stock_meta, upsert_rows


SHANGHAI = ZoneInfo("Asia/Shanghai")
_BREADTH_CACHE_LOCK = threading.Lock()
_BREADTH_CACHE = {}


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


def compute_market_breadth_history(engine, *, days=60, benchmark_symbol="sh000300"):
    """计算最近 N 个交易日主板 MA20/MA60 市场宽度走势（带缓存，按库内最新日期自动失效）。"""
    days = max(5, min(int(days), 180))
    with engine.connect() as conn:
        max_stock_date = conn.execute(select(func.max(stock_daily_bars.c.trade_date))).scalar()
        max_bench_date = conn.execute(
            select(func.max(benchmark_daily_bars.c.trade_date)).where(
                benchmark_daily_bars.c.symbol == benchmark_symbol
            )
        ).scalar()

    if max_stock_date is None:
        return []

    cache_key = (str(engine.url), max_stock_date, max_bench_date, days)
    with _BREADTH_CACHE_LOCK:
        cached = _BREADTH_CACHE.get(cache_key)
        if cached is not None:
            return cached

    # Need ~65 extra trading days (~110 calendar days) before the display window to compute MA60 reliably.
    lookback_calendar_days = int(days * 1.7) + 120
    cutoff_date = max_stock_date - timedelta(days=lookback_calendar_days)

    with engine.connect() as conn:
        stock_rows = conn.execute(
            select(
                stock_daily_bars.c.trade_date,
                stock_daily_bars.c.symbol,
                stock_daily_bars.c.close,
            ).where(stock_daily_bars.c.trade_date >= cutoff_date)
        ).fetchall()
        bench_rows = conn.execute(
            select(
                benchmark_daily_bars.c.trade_date,
                benchmark_daily_bars.c.close,
            )
            .where(
                benchmark_daily_bars.c.symbol == benchmark_symbol,
                benchmark_daily_bars.c.trade_date >= cutoff_date,
            )
            .order_by(benchmark_daily_bars.c.trade_date.asc())
        ).fetchall()

    if not stock_rows:
        return []

    stock_df = pd.DataFrame(stock_rows, columns=["trade_date", "symbol", "close"])
    close_mat = stock_df.pivot_table(index="trade_date", columns="symbol", values="close", aggfunc="last").sort_index()
    ma20_mat = close_mat.rolling(20, min_periods=20).mean()
    ma60_mat = close_mat.rolling(60, min_periods=60).mean()

    valid_total = close_mat.notna().sum(axis=1)
    above_ma20 = (close_mat > ma20_mat).sum(axis=1)
    above_ma60 = (close_mat > ma60_mat).sum(axis=1)
    ma20_ratio_s = (above_ma20 / valid_total.replace(0, np.nan)).fillna(0.0)
    ma60_ratio_s = (above_ma60 / valid_total.replace(0, np.nan)).fillna(0.0)

    bench_map = {}
    if bench_rows:
        bdf = pd.DataFrame(bench_rows, columns=["trade_date", "close"]).set_index("trade_date").sort_index()
        bdf["ma20"] = bdf["close"].rolling(20, min_periods=20).mean()
        bdf["ma60"] = bdf["close"].rolling(60, min_periods=60).mean()
        bdf["ma20_prev5"] = bdf["ma20"].shift(5)
        for dt, row in bdf.iterrows():
            bench_map[dt] = row

    display_dates = list(close_mat.index[-days:])
    series = []
    for dt in display_dates:
        ma20_ratio = float(ma20_ratio_s.loc[dt])
        ma60_ratio = float(ma60_ratio_s.loc[dt])
        stock_count = int(valid_total.loc[dt])

        bench_close = None
        bench_close_above_ma20 = True
        bench_ma20_up = True
        bench_close_above_ma60 = True
        if dt in bench_map:
            brow = bench_map[dt]
            bench_close = round(float(brow["close"]), 2) if not pd.isna(brow["close"]) else None
            if not pd.isna(brow["ma20"]):
                bench_close_above_ma20 = bool(brow["close"] >= brow["ma20"])
            if not pd.isna(brow["ma20"]) and not pd.isna(brow["ma20_prev5"]):
                bench_ma20_up = bool(brow["ma20"] >= brow["ma20_prev5"])
            if not pd.isna(brow["ma60"]):
                bench_close_above_ma60 = bool(brow["close"] >= brow["ma60"])

        bench_ok = bench_close_above_ma20 and bench_ma20_up
        if bench_ok and bench_close_above_ma60 and ma20_ratio >= 0.55 and ma60_ratio >= 0.45:
            regime = "强"
        elif bench_ok and ma20_ratio >= 0.35 and ma60_ratio >= 0.25:
            regime = "中"
        else:
            regime = "弱"

        series.append(
            {
                "date": dt.isoformat() if hasattr(dt, "isoformat") else str(dt),
                "ma20_ratio": round(ma20_ratio, 4),
                "ma60_ratio": round(ma60_ratio, 4),
                "stock_count": stock_count,
                "bench_close": bench_close,
                "regime": regime,
            }
        )

    with _BREADTH_CACHE_LOCK:
        # Keep cache bounded
        if len(_BREADTH_CACHE) >= 16:
            _BREADTH_CACHE.clear()
        _BREADTH_CACHE[cache_key] = series
    return series
