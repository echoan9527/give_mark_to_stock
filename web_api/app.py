import os
from contextlib import contextmanager
from datetime import date

from fastapi import FastAPI, HTTPException, Query

from scan_service import store


app = FastAPI(title="主板信号归档", version="1.0")


@contextmanager
def database():
    conn = store.connect(os.environ.get("SCAN_DB_PATH", "data/scan_runs.sqlite3"))
    try:
        yield conn
    finally:
        conn.close()


@app.get("/api/v1/runs/latest")
def latest():
    with database() as conn:
        return store.get_latest(conn)


@app.get("/api/v1/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/v1/runs/dates")
def dates():
    with database() as conn:
        return {"dates": store.get_dates(conn)}


@app.get("/api/v1/runs")
def runs(execution_date: date = Query(...)):
    with database() as conn:
        return {"runs": store.get_runs_for_date(conn, execution_date.isoformat())}


@app.get("/api/v1/runs/{run_id}")
def run_detail(run_id: str):
    with database() as conn:
        result = store.get_run(conn, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="批次不存在")
    return result
