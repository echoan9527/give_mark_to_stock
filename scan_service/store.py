import json
import sqlite3
from pathlib import Path

import pandas as pd


SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_runs (
    run_id TEXT PRIMARY KEY,
    execution_date TEXT NOT NULL,
    target_date TEXT NOT NULL,
    signal_date TEXT,
    benchmark_date TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    error TEXT,
    log_path TEXT,
    report_dir TEXT,
    pool_count INTEGER,
    active_count INTEGER,
    signal_day_count INTEGER,
    source TEXT,
    market_state TEXT,
    regime_controls TEXT,
    params TEXT
);
CREATE INDEX IF NOT EXISTS idx_scan_runs_date ON scan_runs(execution_date, started_at DESC);
CREATE TABLE IF NOT EXISTS buy_signals (
    run_id TEXT NOT NULL REFERENCES scan_runs(run_id),
    ordinal INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_id, ordinal)
);
CREATE TABLE IF NOT EXISTS sell_checks (
    run_id TEXT NOT NULL REFERENCES scan_runs(run_id),
    ordinal INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_id, ordinal)
);
CREATE TABLE IF NOT EXISTS position_snapshots (
    run_id TEXT NOT NULL REFERENCES scan_runs(run_id),
    ordinal INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_id, ordinal)
);
"""


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    ensure_columns(conn)
    return conn


def ensure_columns(conn):
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(scan_runs)")}
    if "source" not in columns:
        conn.execute("ALTER TABLE scan_runs ADD COLUMN source TEXT")
        conn.commit()


def begin_run(conn, run_id, execution_date, target_date, started_at, log_path, source="scan"):
    with conn:
        conn.execute(
            """INSERT INTO scan_runs
               (run_id, execution_date, target_date, started_at, status, log_path, source)
               VALUES (?, ?, ?, ?, 'running', ?, ?)""",
            (run_id, execution_date, target_date, started_at, str(log_path), source),
        )


def fail_run(conn, run_id, finished_at, error):
    with conn:
        conn.execute(
            "UPDATE scan_runs SET status='failed', finished_at=?, error=? WHERE run_id=?",
            (finished_at, str(error)[:2000], run_id),
        )


def skip_run(conn, run_id, finished_at, reason):
    with conn:
        conn.execute(
            "UPDATE scan_runs SET status='skipped', finished_at=?, error=? WHERE run_id=?",
            (finished_at, str(reason)[:2000], run_id),
        )


def get_success_for_signal_date(conn, signal_date):
    row = conn.execute(
        """SELECT run_id FROM scan_runs
           WHERE status='succeeded' AND signal_date=?
           ORDER BY started_at DESC, run_id DESC LIMIT 1""",
        (signal_date,),
    ).fetchone()
    return get_run(conn, row["run_id"]) if row else None


def _records(frame):
    # pandas handles NaN, timestamps and numpy values in its JSON encoder.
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


def publish_run(conn, run_id, finished_at, result, *, warning=None):
    with conn:
        for table, frame in (
            ("buy_signals", result.signals),
            ("sell_checks", result.sells),
            ("position_snapshots", result.positions),
        ):
            conn.executemany(
                f"INSERT INTO {table} (run_id, ordinal, payload) VALUES (?, ?, ?)",
                (
                    (run_id, i, json.dumps(_normalize_record(row), ensure_ascii=False))
                    for i, row in enumerate(_records(frame))
                ),
            )
        conn.execute(
            """UPDATE scan_runs SET status='succeeded', finished_at=?, error=?,
               signal_date=?, benchmark_date=?, report_dir=?, pool_count=?,
               active_count=?, signal_day_count=?, market_state=?, regime_controls=?,
               params=? WHERE run_id=?""",
            (
                finished_at,
                str(warning)[:2000] if warning else None,
                result.signal_date.strftime("%Y-%m-%d"),
                result.benchmark_date.strftime("%Y-%m-%d") if result.benchmark_date is not None else None,
                str(result.output_paths[0]),
                result.pool_count,
                result.active_count,
                result.signal_day_count,
                json.dumps(result.market_state, ensure_ascii=False, default=str),
                json.dumps(result.regime_controls, ensure_ascii=False, default=str),
                json.dumps(result.params, ensure_ascii=False),
                run_id,
            ),
        )


def get_run(conn, run_id):
    row = conn.execute("SELECT * FROM scan_runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        return None
    run = dict(row)
    for key in ("market_state", "regime_controls", "params"):
        run[key] = json.loads(run[key]) if run[key] else None
    if run["status"] == "succeeded":
        for table in ("buy_signals", "sell_checks", "position_snapshots"):
            run[table] = [
                _normalize_record(json.loads(r["payload"]))
                for r in conn.execute(
                    f"SELECT payload FROM {table} WHERE run_id=? ORDER BY ordinal", (run_id,)
                )
            ]
    return run


def get_latest(conn):
    latest = conn.execute(
        "SELECT run_id FROM scan_runs WHERE status='succeeded' ORDER BY started_at DESC, run_id DESC LIMIT 1"
    ).fetchone()
    recent = conn.execute(
        "SELECT run_id FROM scan_runs ORDER BY started_at DESC, run_id DESC LIMIT 1"
    ).fetchone()
    return {
        "result": get_run(conn, latest["run_id"]) if latest else None,
        "recent_run": get_run(conn, recent["run_id"]) if recent else None,
    }


def get_dates(conn):
    return [
        row["execution_date"]
        for row in conn.execute(
            "SELECT DISTINCT execution_date FROM scan_runs WHERE status='succeeded' ORDER BY execution_date DESC"
        )
    ]


def get_runs_for_date(conn, execution_date):
    return [
        get_run(conn, row["run_id"])
        for row in conn.execute(
            "SELECT run_id FROM scan_runs WHERE execution_date=? ORDER BY started_at DESC, run_id DESC",
            (execution_date,),
        )
    ]
