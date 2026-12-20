import fcntl
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import (
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ENV_LOADED = False
_ENGINE_LOCK = threading.Lock()
_ENGINES = {}


def load_dotenv_if_present(env_path=None):
    """读取项目根目录 .env 文件到环境变量（不覆盖已存在的环境变量）。"""
    global _ENV_LOADED
    if env_path is None and _ENV_LOADED:
        return
    target = Path(env_path) if env_path is not None else (PROJECT_ROOT / ".env")
    if env_path is None:
        _ENV_LOADED = True
    if not target.exists():
        return
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


metadata = MetaData()

stock_meta = Table(
    "stock_meta",
    metadata,
    Column("symbol", String(16), primary_key=True),
    Column("name", String(64), nullable=False),
    Column("board", String(16), nullable=False, default="MAIN"),
    Column("updated_at", String(40), nullable=True),
)

stock_daily_bars = Table(
    "stock_daily_bars",
    metadata,
    Column("symbol", String(16), primary_key=True),
    Column("trade_date", Date, primary_key=True),
    Column("open", Float, nullable=False),
    Column("high", Float, nullable=False),
    Column("low", Float, nullable=False),
    Column("close", Float, nullable=False),
    Column("volume", Float, nullable=False),
    Column("amount", Float, nullable=True),
    Column("outstanding_share", Float, nullable=True),
    Column("turnover", Float, nullable=True),
)

benchmark_daily_bars = Table(
    "benchmark_daily_bars",
    metadata,
    Column("symbol", String(24), primary_key=True),
    Column("trade_date", Date, primary_key=True),
    Column("open", Float, nullable=True),
    Column("high", Float, nullable=True),
    Column("low", Float, nullable=True),
    Column("close", Float, nullable=False),
    Column("volume", Float, nullable=True),
)

positions = Table(
    "positions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("symbol", String(16), nullable=False),
    Column("name", String(64), nullable=False, default=""),
    Column("buy_date", Date, nullable=False),
    Column("buy_price", Float, nullable=False),
    Column("shares", Integer, nullable=False, default=0),
    Column("signal_regime", String(16), nullable=False, default=""),
    Column("note", String(255), nullable=False, default=""),
    Column("status", String(16), nullable=False, default="open"),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
    Index("idx_positions_status_symbol", "status", "symbol"),
)

scan_runs = Table(
    "scan_runs",
    metadata,
    Column("run_id", String(64), primary_key=True),
    Column("execution_date", String(16), nullable=False),
    Column("target_date", String(16), nullable=False),
    Column("signal_date", String(16), nullable=True),
    Column("benchmark_date", String(16), nullable=True),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40), nullable=True),
    Column("status", String(16), nullable=False),
    Column("error", Text, nullable=True),
    Column("log_path", String(255), nullable=True),
    Column("report_dir", String(255), nullable=True),
    Column("pool_count", Integer, nullable=True),
    Column("active_count", Integer, nullable=True),
    Column("signal_day_count", Integer, nullable=True),
    Column("progress_done", Integer, nullable=True),
    Column("progress_total", Integer, nullable=True),
    Column("progress_valid", Integer, nullable=True),
    Column("progress_skipped", Integer, nullable=True),
    Column("progress_message", String(255), nullable=True),
    Column("source", String(32), nullable=True),
    Column("market_state", Text, nullable=True),
    Column("regime_controls", Text, nullable=True),
    Column("params", Text, nullable=True),
    Index("idx_scan_runs_date", "execution_date", "started_at"),
    Index("idx_scan_runs_status_signal", "status", "signal_date"),
)

buy_signals = Table(
    "buy_signals",
    metadata,
    Column("run_id", String(64), ForeignKey("scan_runs.run_id", ondelete="CASCADE"), primary_key=True),
    Column("ordinal", Integer, primary_key=True),
    Column("symbol", String(16), nullable=True),
    Column("name", String(64), nullable=True),
    Column("score", Float, nullable=True),
    Column("payload", Text, nullable=False),
)

sell_checks = Table(
    "sell_checks",
    metadata,
    Column("run_id", String(64), ForeignKey("scan_runs.run_id", ondelete="CASCADE"), primary_key=True),
    Column("ordinal", Integer, primary_key=True),
    Column("symbol", String(16), nullable=True),
    Column("action", String(32), nullable=True),
    Column("trigger_reason", String(64), nullable=True),
    Column("payload", Text, nullable=False),
)

position_snapshots = Table(
    "position_snapshots",
    metadata,
    Column("run_id", String(64), ForeignKey("scan_runs.run_id", ondelete="CASCADE"), primary_key=True),
    Column("ordinal", Integer, primary_key=True),
    Column("symbol", String(16), nullable=True),
    Column("payload", Text, nullable=False),
)

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(64), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("display_name", String(64), nullable=False, default=""),
    Column("is_active", Integer, nullable=False, default=1),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
)

user_sessions = Table(
    "user_sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("expires_at", String(40), nullable=False),
    Column("created_at", String(40), nullable=False),
    Index("idx_user_sessions_user", "user_id"),
)


def resolve_database_url(db=None):
    """解析数据库连接串；支持 MySQL URL、SQLite URL 或兼容旧的 SQLite 文件路径。"""
    load_dotenv_if_present()
    raw = db
    if raw is None or str(raw).strip() == "":
        raw = os.environ.get("DATABASE_URL") or os.environ.get("SCAN_DB_PATH") or "data/scan_runs.sqlite3"
    raw_str = str(raw).strip()
    if "://" in raw_str:
        return raw_str
    path = Path(raw_str).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def _setup_sqlite_pragmas(engine):
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            if ":memory:" not in str(engine.url):
                cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()


def ensure_schema(engine):
    metadata.create_all(engine)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    if "scan_runs" in existing_tables:
        cols = {col["name"] for col in inspector.get_columns("scan_runs")}
        missing_ddl = {
            "source": "ALTER TABLE scan_runs ADD COLUMN source VARCHAR(32)",
            "progress_done": "ALTER TABLE scan_runs ADD COLUMN progress_done INTEGER",
            "progress_total": "ALTER TABLE scan_runs ADD COLUMN progress_total INTEGER",
            "progress_valid": "ALTER TABLE scan_runs ADD COLUMN progress_valid INTEGER",
            "progress_skipped": "ALTER TABLE scan_runs ADD COLUMN progress_skipped INTEGER",
            "progress_message": "ALTER TABLE scan_runs ADD COLUMN progress_message VARCHAR(255)",
        }
        with engine.begin() as conn:
            for col_name, ddl in missing_ddl.items():
                if col_name not in cols:
                    conn.execute(text(ddl))
    for table_name, extra_cols in (
        ("buy_signals", {"symbol": "VARCHAR(16)", "name": "VARCHAR(64)", "score": "FLOAT"}),
        ("sell_checks", {"symbol": "VARCHAR(16)", "action": "VARCHAR(32)", "trigger_reason": "VARCHAR(64)"}),
        ("position_snapshots", {"symbol": "VARCHAR(16)"}),
    ):
        if table_name not in existing_tables:
            continue
        cols = {col["name"] for col in inspector.get_columns(table_name)}
        with engine.begin() as conn:
            for col_name, col_type in extra_cols.items():
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))


def get_engine(db=None):
    url = resolve_database_url(db)
    with _ENGINE_LOCK:
        engine = _ENGINES.get(url)
        if engine is not None:
            return engine
        if url.startswith("sqlite"):
            engine = create_engine(
                url,
                future=True,
                connect_args={"timeout": 30, "check_same_thread": False},
            )
            _setup_sqlite_pragmas(engine)
        else:
            engine = create_engine(
                url,
                future=True,
                pool_pre_ping=True,
                pool_recycle=1800,
                pool_size=10,
                max_overflow=10,
            )
        ensure_schema(engine)
        _ENGINES[url] = engine
        return engine


def dispose_engine(db=None):
    url = resolve_database_url(db)
    with _ENGINE_LOCK:
        engine = _ENGINES.pop(url, None)
    if engine is not None:
        engine.dispose()


def upsert_rows(conn, table, rows, update_cols, *, chunk_size=1000):
    if not rows:
        return
    dialect_name = conn.dialect.name
    pk_cols = [col.name for col in table.primary_key.columns]

    for start in range(0, len(rows), chunk_size):
        batch = rows[start : start + chunk_size]
        if dialect_name == "mysql":
            stmt = mysql_insert(table).values(batch)
            update_map = {col: stmt.inserted[col] for col in update_cols}
            conn.execute(stmt.on_duplicate_key_update(**update_map))
        elif dialect_name == "sqlite":
            stmt = sqlite_insert(table).values(batch)
            update_map = {col: stmt.excluded[col] for col in update_cols}
            conn.execute(stmt.on_conflict_do_update(index_elements=pk_cols, set_=update_map))
        else:
            conn.execute(table.insert(), batch)


@contextmanager
def acquire_scan_lock(engine, lock_name="main_board_signal_scan"):
    """MySQL 使用 GET_LOCK 分布式会话锁；SQLite 回退到本地文件锁。"""
    if engine.dialect.name == "mysql":
        with engine.connect() as lock_conn:
            acquired = lock_conn.execute(
                text("SELECT GET_LOCK(:name, 0)"),
                {"name": lock_name},
            ).scalar()
            if acquired != 1:
                raise RuntimeError("已有扫描任务运行中")
            try:
                yield
            finally:
                try:
                    lock_conn.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})
                except Exception:
                    pass
        return

    db_file = engine.url.database
    if not db_file or db_file == ":memory:":
        yield
        return
    lock_path = Path(db_file).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("已有扫描任务运行中") from exc
        yield
