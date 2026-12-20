from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import and_, delete, func, insert, select, update

from scan_service.db import positions, stock_daily_bars, stock_meta


SHANGHAI = ZoneInfo("Asia/Shanghai")

POSITION_COLUMNS = [
    "代码",
    "名称",
    "买入日",
    "买入价",
    "买入数量",
    "当前收盘",
    "持仓市值",
    "止损线",
    "止盈启动线",
    "信号日市场环境",
    "备注",
]


def _now_iso():
    return datetime.now(SHANGHAI).isoformat()


def normalize_symbol(value):
    text = str(value or "").strip().replace(",", "")
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    if text.isdigit():
        return text.zfill(6)
    return text


def _serialize_row(row):
    item = dict(row._mapping)
    if isinstance(item.get("buy_date"), date):
        item["buy_date"] = item["buy_date"].isoformat()
    return item


def _lookup_stock_name(conn, symbol):
    return conn.execute(select(stock_meta.c.name).where(stock_meta.c.symbol == symbol)).scalar()


def _latest_quotes_map(conn, symbols):
    if not symbols:
        return {}
    latest_subq = (
        select(
            stock_daily_bars.c.symbol,
            func.max(stock_daily_bars.c.trade_date).label("max_date"),
        )
        .where(stock_daily_bars.c.symbol.in_(list(symbols)))
        .group_by(stock_daily_bars.c.symbol)
        .subquery()
    )
    stmt = select(
        stock_daily_bars.c.symbol,
        stock_daily_bars.c.trade_date,
        stock_daily_bars.c.close,
    ).join(
        latest_subq,
        and_(
            stock_daily_bars.c.symbol == latest_subq.c.symbol,
            stock_daily_bars.c.trade_date == latest_subq.c.max_date,
        ),
    )
    quotes = {}
    for sym, trade_dt, close in conn.execute(stmt):
        quotes[sym] = {
            "latest_trade_date": trade_dt.isoformat() if isinstance(trade_dt, date) else str(trade_dt),
            "latest_close": float(close) if close is not None else None,
        }
    return quotes


def _attach_quote_fields(item, quote):
    buy_price = float(item["buy_price"])
    shares = int(item["shares"] or 0)
    cost_value = round(buy_price * shares, 2)
    latest_close = quote.get("latest_close") if quote else None
    latest_date = quote.get("latest_trade_date") if quote else None
    if latest_close is not None and buy_price > 0:
        market_value = round(latest_close * shares, 2)
        unrealized_pnl = round((latest_close - buy_price) * shares, 2)
        unrealized_pnl_rate = latest_close / buy_price - 1
    else:
        market_value = None
        unrealized_pnl = None
        unrealized_pnl_rate = None
    return {
        **item,
        "latest_close": round(latest_close, 3) if latest_close is not None else None,
        "latest_trade_date": latest_date,
        "cost_value": cost_value,
        "market_value": market_value,
        "unrealized_pnl": unrealized_pnl,
        "unrealized_pnl_rate": unrealized_pnl_rate,
    }


def list_positions(engine, *, status="open", include_quotes=False):
    stmt = select(positions)
    if status and status != "all":
        stmt = stmt.where(positions.c.status == status)
    stmt = stmt.order_by(positions.c.status.asc(), positions.c.buy_date.desc(), positions.c.id.desc())
    with engine.connect() as conn:
        items = [_serialize_row(row) for row in conn.execute(stmt)]
        if not include_quotes or not items:
            return items
        quotes = _latest_quotes_map(conn, {item["symbol"] for item in items})
        return [_attach_quote_fields(item, quotes.get(item["symbol"])) for item in items]


def get_position(engine, position_id):
    with engine.connect() as conn:
        row = conn.execute(select(positions).where(positions.c.id == position_id)).fetchone()
    return _serialize_row(row) if row is not None else None


def create_position(
    engine,
    *,
    symbol,
    name="",
    buy_date,
    buy_price,
    shares=0,
    signal_regime="",
    note="",
    status="open",
):
    code = normalize_symbol(symbol)
    if not code or not code.isdigit() or len(code) != 6:
        raise ValueError("股票代码必须为 6 位数字")
    parsed_date = buy_date if isinstance(buy_date, date) else pd.to_datetime(buy_date).date()
    price = float(buy_price)
    if price <= 0:
        raise ValueError("买入价必须大于 0")
    qty = int(shares)
    if qty < 0:
        raise ValueError("买入数量不能为负数")
    status = status if status in {"open", "closed"} else "open"
    now = _now_iso()

    with engine.begin() as conn:
        resolved_name = str(name or "").strip() or (_lookup_stock_name(conn, code) or "")
        result = conn.execute(
            insert(positions).values(
                symbol=code,
                name=resolved_name,
                buy_date=parsed_date,
                buy_price=price,
                shares=qty,
                signal_regime=str(signal_regime or "").strip(),
                note=str(note or "").strip(),
                status=status,
                created_at=now,
                updated_at=now,
            )
        )
        new_id = result.inserted_primary_key[0]
        row = conn.execute(select(positions).where(positions.c.id == new_id)).fetchone()
    return _serialize_row(row)


def update_position(engine, position_id, fields):
    allowed = {"symbol", "name", "buy_date", "buy_price", "shares", "signal_regime", "note", "status"}
    updates = {}
    for key, value in fields.items():
        if key not in allowed or value is None:
            continue
        if key == "symbol":
            code = normalize_symbol(value)
            if not code or not code.isdigit() or len(code) != 6:
                raise ValueError("股票代码必须为 6 位数字")
            updates["symbol"] = code
        elif key == "buy_date":
            updates["buy_date"] = value if isinstance(value, date) else pd.to_datetime(value).date()
        elif key == "buy_price":
            price = float(value)
            if price <= 0:
                raise ValueError("买入价必须大于 0")
            updates["buy_price"] = price
        elif key == "shares":
            qty = int(value)
            if qty < 0:
                raise ValueError("买入数量不能为负数")
            updates["shares"] = qty
        elif key == "status":
            if value not in {"open", "closed"}:
                raise ValueError("状态只能是 open 或 closed")
            updates["status"] = value
        else:
            updates[key] = str(value).strip()

    with engine.begin() as conn:
        existing = conn.execute(select(positions).where(positions.c.id == position_id)).fetchone()
        if existing is None:
            return None
        if updates:
            updates["updated_at"] = _now_iso()
            conn.execute(update(positions).where(positions.c.id == position_id).values(**updates))
        row = conn.execute(select(positions).where(positions.c.id == position_id)).fetchone()
    return _serialize_row(row)


def delete_position(engine, position_id):
    with engine.begin() as conn:
        result = conn.execute(delete(positions).where(positions.c.id == position_id))
    return result.rowcount > 0


def load_open_positions_df(engine, *, stop_loss_rate=-0.09, trail_trigger=0.20):
    items = list_positions(engine, status="open")
    if not items:
        return pd.DataFrame(columns=POSITION_COLUMNS)
    rows = []
    for item in items:
        buy_price = float(item["buy_price"])
        rows.append(
            {
                "代码": normalize_symbol(item["symbol"]),
                "名称": item["name"],
                "买入日": item["buy_date"],
                "买入价": buy_price,
                "买入数量": int(item["shares"]),
                "当前收盘": "",
                "持仓市值": "",
                "止损线": round(buy_price * (1 + stop_loss_rate), 3),
                "止盈启动线": round(buy_price * (1 + trail_trigger), 3),
                "信号日市场环境": item["signal_regime"],
                "备注": item["note"],
            }
        )
    return pd.DataFrame(rows, columns=POSITION_COLUMNS)
