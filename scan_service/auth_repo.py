import argparse
import hashlib
import hmac
import secrets
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, insert, select, update

from scan_service import db
from scan_service.db import user_sessions, users


SHANGHAI = ZoneInfo("Asia/Shanghai")
PBKDF2_ITERATIONS = 310_000
SESSION_TTL_DAYS = 30


def _now():
    return datetime.now(SHANGHAI)


def hash_password(password: str) -> str:
    if not password or len(password) < 6:
        raise ValueError("密码长度至少为 6 位")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
    except ValueError:
        return False
    salt, expected = parts[2], parts[3]
    computed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    ).hex()
    return hmac.compare_digest(computed, expected)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _public_user(row):
    m = row._mapping
    return {
        "id": m["id"],
        "username": m["username"],
        "display_name": m["display_name"] or m["username"],
    }


def count_users(engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(select(func.count()).select_from(users)).scalar() or 0)


def create_or_update_user(engine, username: str, password: str, *, display_name: str = ""):
    uname = str(username or "").strip()
    if not uname or len(uname) > 64:
        raise ValueError("用户名不能为空且不超过 64 位")
    pw_hash = hash_password(password)
    now_iso = _now().isoformat()
    with engine.begin() as conn:
        existing = conn.execute(select(users).where(users.c.username == uname)).fetchone()
        if existing is None:
            result = conn.execute(
                insert(users).values(
                    username=uname,
                    password_hash=pw_hash,
                    display_name=display_name or uname,
                    is_active=1,
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            uid = result.inserted_primary_key[0]
        else:
            uid = existing._mapping["id"]
            conn.execute(
                update(users)
                .where(users.c.id == uid)
                .values(
                    password_hash=pw_hash,
                    display_name=display_name or existing._mapping["display_name"] or uname,
                    is_active=1,
                    updated_at=now_iso,
                )
            )
            conn.execute(delete(user_sessions).where(user_sessions.c.user_id == uid))
        row = conn.execute(select(users).where(users.c.id == uid)).fetchone()
    return _public_user(row)


def authenticate_user(engine, username: str, password: str):
    uname = str(username or "").strip()
    if not uname or not password:
        return None
    with engine.connect() as conn:
        row = conn.execute(select(users).where(users.c.username == uname)).fetchone()
    if row is None or not row._mapping["is_active"]:
        return None
    if not verify_password(password, row._mapping["password_hash"]):
        return None
    return _public_user(row)


def create_session(engine, user_id: int, *, ttl_days: int = SESSION_TTL_DAYS) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = _now()
    expires_at = (now + timedelta(days=ttl_days)).isoformat()
    with engine.begin() as conn:
        # Prune expired sessions opportunistically
        conn.execute(delete(user_sessions).where(user_sessions.c.expires_at < now.isoformat()))
        conn.execute(
            insert(user_sessions).values(
                token_hash=token_hash,
                user_id=user_id,
                expires_at=expires_at,
                created_at=now.isoformat(),
            )
        )
    return raw_token


def get_user_by_session(engine, raw_token: str):
    if not raw_token:
        return None
    token_hash = _hash_token(raw_token)
    now_iso = _now().isoformat()
    stmt = (
        select(users, user_sessions.c.expires_at)
        .join(user_sessions, users.c.id == user_sessions.c.user_id)
        .where(user_sessions.c.token_hash == token_hash)
    )
    with engine.connect() as conn:
        row = conn.execute(stmt).fetchone()
    if row is None:
        return None
    m = row._mapping
    if not m["is_active"] or m["expires_at"] < now_iso:
        revoke_session(engine, raw_token)
        return None
    return _public_user(row)


def revoke_session(engine, raw_token: str):
    if not raw_token:
        return
    token_hash = _hash_token(raw_token)
    with engine.begin() as conn:
        conn.execute(delete(user_sessions).where(user_sessions.c.token_hash == token_hash))


def change_password(engine, user_id: int, old_password: str, new_password: str, *, keep_token: str = ""):
    new_hash = hash_password(new_password)
    keep_hash = _hash_token(keep_token) if keep_token else None
    with engine.begin() as conn:
        row = conn.execute(select(users).where(users.c.id == user_id)).fetchone()
        if row is None:
            raise ValueError("用户不存在")
        if not verify_password(old_password, row._mapping["password_hash"]):
            raise ValueError("原密码不正确")
        conn.execute(
            update(users)
            .where(users.c.id == user_id)
            .values(password_hash=new_hash, updated_at=_now().isoformat())
        )
        if keep_hash:
            conn.execute(
                delete(user_sessions).where(
                    user_sessions.c.user_id == user_id,
                    user_sessions.c.token_hash != keep_hash,
                )
            )
        else:
            conn.execute(delete(user_sessions).where(user_sessions.c.user_id == user_id))


def main():
    parser = argparse.ArgumentParser(description="管理主板实盘信号系统 Web 登录用户")
    parser.add_argument("username", help="登录用户名")
    parser.add_argument("password", help="登录密码（至少 6 位）")
    parser.add_argument("--display-name", default="", help="显示名称")
    parser.add_argument("--db", default=None, help="数据库连接串（默认读取 DATABASE_URL）")
    args = parser.parse_args()
    engine = db.get_engine(args.db)
    user = create_or_update_user(engine, args.username, args.password, display_name=args.display_name)
    print(f"已创建/更新用户: {user['username']} (id={user['id']})")


if __name__ == "__main__":
    sys.exit(main())
