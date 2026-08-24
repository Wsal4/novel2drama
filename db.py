# -*- coding: utf-8 -*-
"""db.py - SQLite 数据层（用户/会话/邀请码/积分流水/历史记录/API Key/站点配置）

零第三方依赖，Python 标准库 sqlite3。
写操作使用全局锁串行化，读操作按需开连接，兼容 ThreadingHTTPServer 多线程。
"""

import datetime
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading

# 打包成 exe 后：数据文件（含数据库）写到 exe 同目录，保证可写且持久
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_FILE = os.path.join(DATA_DIR, "novel2drama.db")
WRITE_LOCK = threading.Lock()

DEFAULT_SETTINGS = {
    "enable_credits": "0",           # 积分开关：1 开 / 0 关（关闭时生成与评分不扣积分）
    "register_open": "1",       # 是否开放注册
    "invite_required": "1",     # 注册是否需要邀请码
    "register_credits": "20",   # 注册赠送积分
    "cost_stage1": "2",         # 阶段1 每次生成消耗
    "cost_stage2_per_ep": "2",  # 阶段2 每集消耗
    "cost_stage3": "1",         # 阶段3 每次生成消耗
    "cost_stage4": "1",         # 阶段4 每次生成消耗
    "cost_score": "1",          # 评分每次消耗
    "memory_enabled": "1",      # 剧集记忆：1 开 / 0 关（生成后续集数时注入角色状态/剧情/钩子记忆并自动提取）
    "admin_pass_hash": "",      # 后台管理密码哈希（非空时启用）
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user',
    credits       INTEGER NOT NULL DEFAULT 0,
    banned        INTEGER NOT NULL DEFAULT 0,
    invited_by    INTEGER,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code       TEXT PRIMARY KEY,
    creator_id INTEGER,
    used_by    INTEGER,
    used_at    TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS credits_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    delta      INTEGER NOT NULL,
    balance    INTEGER NOT NULL,
    reason     TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    key          TEXT PRIMARY KEY,
    owner        TEXT NOT NULL DEFAULT 'admin',
    source_name  TEXT,
    char_count   INTEGER DEFAULT 0,
    chapter_count INTEGER DEFAULT 0,
    source_text  TEXT,
    stages       TEXT,
    task         TEXT,
    created_at   TEXT,
    updated_at   TEXT
);
CREATE TABLE IF NOT EXISTS api_keys (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    base_url   TEXT NOT NULL,
    api_key    TEXT NOT NULL,
    model      TEXT NOT NULL,
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    k TEXT PRIMARY KEY,
    v TEXT
);
"""


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _conn():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB_FILE, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _exec(sql, args=(), commit=True):
    with WRITE_LOCK:
        c = _conn()
        try:
            cur = c.execute(sql, args)
            if commit:
                c.commit()
            return cur
        finally:
            c.close()


def _query(sql, args=()):
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()


def _query_one(sql, args=()):
    c = _conn()
    try:
        r = c.execute(sql, args).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


# ---------- 初始化 ----------
def init_db():
    """建表 + 默认设置。不再创建 admin 账号：后台管理走独立管理密码（settings.admin_pass_hash）"""
    os.makedirs(DATA_DIR, exist_ok=True)
    with WRITE_LOCK:
        c = _conn()
        try:
            c.executescript(SCHEMA)
            for k, v in DEFAULT_SETTINGS.items():
                c.execute("INSERT OR IGNORE INTO settings(k, v) VALUES (?, ?)", (k, v))
            # 迁移：历史遗留的 admin 账号降级为普通账号（管理权限统一放后台管理密码）
            c.execute("UPDATE users SET role = 'user' WHERE role = 'admin'")
            # 兼容旧库：首次升级时若无管理密码，则写入默认 admin123
            row = c.execute("SELECT v FROM settings WHERE k = 'admin_pass_hash'").fetchone()
            if not row or not row["v"]:
                c.execute("UPDATE settings SET v = ? WHERE k = 'admin_pass_hash'", (hash_password("admin123"),))
            c.commit()
        finally:
            c.close()


# ---------- 后台管理密码 ----------
def get_admin_pass_hash():
    r = _query("SELECT v FROM settings WHERE k = 'admin_pass_hash'")
    return r[0]["v"] if r else ""


def set_admin_pass_hash(new_pw):
    """设置/修改后台管理密码（new_pw 为空表示禁用密码登录，不推荐）"""
    with WRITE_LOCK:
        c = _conn()
        try:
            if new_pw:
                c.execute("UPDATE settings SET v = ? WHERE k = 'admin_pass_hash'", (hash_password(new_pw),))
            else:
                c.execute("UPDATE settings SET v = '' WHERE k = 'admin_pass_hash'")
            c.commit()
        finally:
            c.close()


def verify_admin_password(pw):
    stored = get_admin_pass_hash()
    if not stored:
        return False
    return verify_password(pw, stored)


# ---------- 后台管理会话 token ----------
def get_admin_token():
    r = _query("SELECT v FROM settings WHERE k = 'admin_token'")
    return r[0]["v"] if r else ""


def set_admin_token(tok):
    _exec("INSERT OR REPLACE INTO settings(k, v) VALUES ('admin_token', ?)", (tok,))


# ---------- 密码 ----------
def hash_password(pw):
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return "%s$%s" % (salt, h)


def verify_password(pw, stored):
    try:
        salt, h = stored.split("$", 1)
    except Exception:  # noqa: BLE001
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return secrets.compare_digest(calc, h)


# ---------- 用户 ----------
def public_user(u):
    return {
        "id": u["id"],
        "username": u["username"],
        "role": u["role"],
        "credits": u["credits"],
        "banned": u["banned"],
        "invited_by": u["invited_by"],
        "created_at": u["created_at"],
    }


def create_user(username, password, role="user", invited_by=None):
    if get_user_by_name(username):
        return None
    ph = hash_password(password)
    _exec("INSERT INTO users(username, password_hash, role, credits, invited_by, created_at) VALUES (?,?,?,0,?,?)",
          (username, ph, role, invited_by, _now()))
    return get_user_by_name(username)


def get_user_by_name(username):
    return _query_one("SELECT * FROM users WHERE username = ?", (username,))


def get_user_by_id(uid):
    return _query_one("SELECT * FROM users WHERE id = ?", (uid,))


def list_users():
    return _query("SELECT * FROM users ORDER BY id")


def delete_user(uid):
    """删除用户及其会话/积分流水/生成记录（级联清理）"""
    u = get_user_by_id(uid)
    if not u:
        return False
    with WRITE_LOCK:
        c = _conn()
        try:
            c.execute("DELETE FROM users WHERE id = ?", (uid,))
            c.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
            c.execute("DELETE FROM credits_log WHERE user_id = ?", (uid,))
            c.execute("DELETE FROM history WHERE owner = ?", (u["username"],))
            c.commit()
        finally:
            c.close()
    return True


def set_user_credits(uid, new_balance, reason=""):
    u = get_user_by_id(uid)
    if not u:
        return False
    delta = int(new_balance) - int(u["credits"])
    _exec("UPDATE users SET credits = ? WHERE id = ?", (int(new_balance), uid))
    if delta:
        _exec("INSERT INTO credits_log(user_id, delta, balance, reason, created_at) VALUES (?,?,?,?,?)",
              (uid, delta, int(new_balance), reason or "管理员调整", _now()))
    return True


def set_user_banned(uid, banned):
    _exec("UPDATE users SET banned = ? WHERE id = ?", (1 if banned else 0, uid))


def set_user_password(uid, new_pw):
    _exec("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_pw), uid))


# ---------- 会话 ----------
def create_session(user_id):
    token = secrets.token_hex(32)
    now = _now()
    expires = (datetime.datetime.now() + datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    _exec("INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES (?,?,?,?)", (token, user_id, now, expires))
    return token


def get_session_user(token):
    if not token:
        return None
    r = _query_one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires_at > ?",
        (token, _now()),
    )
    return r


def delete_session(token):
    _exec("DELETE FROM sessions WHERE token = ?", (token,))


# ---------- 邀请码 ----------
def create_invite(creator_id, count=1):
    codes = []
    for _ in range(max(1, count)):
        code = secrets.token_hex(4).upper()
        _exec("INSERT INTO invites(code, creator_id, created_at) VALUES (?,?,?)", (code, creator_id, _now()))
        codes.append(code)
    return codes


def use_invite(code, user_id):
    if not code:
        return False
    with WRITE_LOCK:
        c = _conn()
        try:
            r = c.execute("SELECT * FROM invites WHERE code = ? AND used_by IS NULL", (code,)).fetchone()
            if not r:
                return False
            c.execute("UPDATE invites SET used_by = ?, used_at = ? WHERE code = ?", (user_id, _now(), code))
            c.commit()
            return True
        finally:
            c.close()


def list_invites():
    return _query("SELECT * FROM invites ORDER BY created_at DESC")


# ---------- 积分 ----------
def charge_credits(user_id, cost, reason=""):
    """原子扣减积分；余额不足返回 False；成功写入流水"""
    if cost <= 0:
        return True
    with WRITE_LOCK:
        c = _conn()
        try:
            cur = c.execute("UPDATE users SET credits = credits - ? WHERE id = ? AND credits >= ?", (cost, user_id, cost))
            if cur.rowcount == 0:
                return False
            u = c.execute("SELECT credits FROM users WHERE id = ?", (user_id,)).fetchone()
            c.execute("INSERT INTO credits_log(user_id, delta, balance, reason, created_at) VALUES (?,?,?,?,?)",
                      (user_id, -cost, u["credits"], reason, _now()))
            c.commit()
            return True
        finally:
            c.close()


def add_credits(user_id, amount, reason=""):
    """手动加积分（如注册赠送、管理员发放）"""
    with WRITE_LOCK:
        c = _conn()
        try:
            c.execute("UPDATE users SET credits = credits + ? WHERE id = ?", (amount, user_id))
            u = c.execute("SELECT credits FROM users WHERE id = ?", (user_id,)).fetchone()
            c.execute("INSERT INTO credits_log(user_id, delta, balance, reason, created_at) VALUES (?,?,?,?,?)",
                      (user_id, amount, u["credits"], reason, _now()))
            c.commit()
        finally:
            c.close()


def credits_logs(user_id=None, limit=500):
    if user_id is not None:
        rows = _query("SELECT * FROM credits_log WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit))
    else:
        rows = _query("SELECT * FROM credits_log ORDER BY id DESC LIMIT ?", (limit,))
    names = {u["id"]: u["username"] for u in list_users()}
    for r in rows:
        r["username"] = names.get(r["user_id"], "?")
    return rows


# ---------- 历史记录（SQLite） ----------
def _stages_to_str(stages):
    return json.dumps(stages or {}, ensure_ascii=False)


def _stages_from_str(s):
    try:
        return json.loads(s) if s else {}
    except Exception:  # noqa: BLE001
        return {}


def history_list(owner=None):
    if owner is None:
        rows = _query("SELECT * FROM history ORDER BY updated_at DESC")
    else:
        rows = _query("SELECT * FROM history WHERE owner = ? ORDER BY updated_at DESC", (owner,))
    out = []
    for r in rows:
        stages = _stages_from_str(r["stages"])
        task = {}
        try:
            task = json.loads(r["task"]) if r["task"] else {}
        except Exception:  # noqa: BLE001
            task = {}
        out.append({
            "key": r["key"],
            "owner": r["owner"],
            "source_name": r["source_name"] or "",
            "char_count": r["char_count"] or 0,
            "chapter_count": r["chapter_count"] or 0,
            "created_at": r["created_at"] or "",
            "updated_at": r["updated_at"] or "",
            "has": {"stage%d" % i: bool(stages.get("stage%d" % i)) for i in range(0, 5)} | {"score": bool(stages.get("score")), "plan": bool(stages.get("plan"))},
            "has_source": bool(r["source_text"]),
            "task": task,
        })
    return out


def history_meta_from_row(r):
    stages = _stages_from_str(r.get("stages") or "")
    task = {}
    try:
        task = json.loads(r["task"]) if r.get("task") else {}
    except Exception:  # noqa: BLE001
        task = {}
    return {
        "key": r["key"],
        "owner": r["owner"],
        "source_name": r["source_name"] or "",
        "char_count": r["char_count"] or 0,
        "chapter_count": r["chapter_count"] or 0,
        "created_at": r["created_at"] or "",
        "updated_at": r["updated_at"] or "",
        "has": {"stage%d" % i: bool(stages.get("stage%d" % i)) for i in range(0, 5)} | {"score": bool(stages.get("score")), "plan": bool(stages.get("plan"))},
        "has_source": bool(r.get("source_text")),
        "task": task,
    }


def history_get(key):
    return _query_one("SELECT * FROM history WHERE key = ?", (key,))


def history_exists(owner, key):
    return _query_one("SELECT 1 FROM history WHERE owner = ? AND key = ?", (owner, key)) is not None


def history_upsert(owner, items):
    """按 key 覆盖式保存多条记录，返回最新列表视图（updated_at 倒序）"""
    now = _now()
    with WRITE_LOCK:
        c = _conn()
        try:
            for it in items:
                key = it.get("key", "")
                if not key:
                    continue
                old = c.execute("SELECT * FROM history WHERE key = ?", (key,)).fetchone()
                if not old:
                    c.execute("INSERT INTO history(key, owner, source_name, char_count, chapter_count, source_text, stages, task, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (key, owner, it.get("source_name", key), it.get("char_count", 0), it.get("chapter_count", 0),
                               it.get("source_text") or "", _stages_to_str(it.get("results") or {}),
                               json.dumps(it.get("task") or {}, ensure_ascii=False), now, now))
                else:
                    source_text = it.get("source_text") or old["source_text"] or ""
                    task = json.dumps(it.get("task") or {}, ensure_ascii=False) if "task" in it else (old["task"] or "{}")
                    c.execute("UPDATE history SET source_name=?, char_count=?, chapter_count=?, source_text=?, stages=?, task=?, updated_at=? WHERE key=?",
                              (it.get("source_name", key), it.get("char_count", 0), it.get("chapter_count", 0), source_text,
                               _stages_to_str(it.get("results") or {}), task, now, key))
            c.commit()
            rows = c.execute("SELECT * FROM history WHERE owner = ? ORDER BY updated_at DESC", (owner,)).fetchall()
            return [history_meta_from_row(dict(r)) for r in rows]
        finally:
            c.close()


def history_checkpoint_stage2(owner, gen_key, gen_source, episodes_map, ep_no, ep_state):
    """阶段2 逐集断点落盘：更新 stages.stage2（保留历史已完成集）与 task.stage2.episodes"""
    now = _now()
    with WRITE_LOCK:
        c = _conn()
        try:
            old = c.execute("SELECT * FROM history WHERE key = ?", (gen_key,)).fetchone()
            if not old:
                c.execute("INSERT INTO history(key, owner, source_name, created_at, updated_at) VALUES (?,?,?,?,?)",
                          (gen_key, owner, gen_source, now, now))
                old = c.execute("SELECT * FROM history WHERE key = ?", (gen_key,)).fetchone()
            stages = _stages_from_str(old["stages"])
            old_eps = stages.get("stage2")
            if isinstance(old_eps, list):
                old_map = {e.get("no"): e for e in old_eps if e.get("no")}
            else:
                old_map = {}
            old_map.update(episodes_map)
            stages["stage2"] = [old_map[n] for n in sorted(old_map)]
            t = {}
            try:
                t = json.loads(old["task"]) if old["task"] else {}
            except Exception:  # noqa: BLE001
                t = {}
            st2 = dict(t.get("stage2") or {})
            eps_task = dict(st2.get("episodes") or {})
            eps_task[ep_no] = ep_state
            st2["episodes"] = eps_task
            t["stage2"] = st2
            c.execute("UPDATE history SET stages=?, task=?, source_name=?, updated_at=? WHERE key=?",
                      (_stages_to_str(stages), json.dumps(t, ensure_ascii=False), gen_source, now, gen_key))
            c.commit()
        finally:
            c.close()


def history_set_task(owner, key, source_name, **fields):
    """局部更新 history 的 task 字段（如 director/plan），不触碰 stages 与结果；key 不存在时创建占位行。"""
    now = _now()
    with WRITE_LOCK:
        c = _conn()
        try:
            old = c.execute("SELECT * FROM history WHERE key = ?", (key,)).fetchone()
            if not old:
                c.execute("INSERT INTO history(key, owner, source_name, created_at, updated_at) VALUES (?,?,?,?,?)",
                          (key, owner, source_name, now, now))
                old = c.execute("SELECT * FROM history WHERE key = ?", (key,)).fetchone()
            t = {}
            try:
                t = json.loads(old["task"]) if old["task"] else {}
            except Exception:  # noqa: BLE001
                t = {}
            for k, v in fields.items():
                if v is None:
                    t.pop(k, None)
                else:
                    t[k] = v
            c.execute("UPDATE history SET task=?, source_name=?, updated_at=? WHERE key=?",
                      (json.dumps(t, ensure_ascii=False), source_name, now, key))
            c.commit()
        finally:
            c.close()


def history_delete(key, owner=None):
    with WRITE_LOCK:
        c = _conn()
        try:
            if owner is None:
                c.execute("DELETE FROM history WHERE key = ?", (key,))
            else:
                c.execute("DELETE FROM history WHERE key = ? AND owner = ?", (key, owner))
            c.commit()
        finally:
            c.close()


# ---------- API Key（服务端集中管理） ----------
def list_api_keys():
    return _query("SELECT * FROM api_keys ORDER BY id")


def add_api_key(name, base_url, api_key, model):
    _exec("INSERT INTO api_keys(name, base_url, api_key, model, created_at) VALUES (?,?,?,?,?)",
          (name, base_url, api_key, model, _now()))


def set_api_key_enabled(kid, enabled):
    _exec("UPDATE api_keys SET enabled = ? WHERE id = ?", (1 if enabled else 0, kid))


def delete_api_key(kid):
    _exec("DELETE FROM api_keys WHERE id = ?", (kid,))


def default_api_key():
    """返回第一个启用的服务端 Key，用于用户未自填 Key 时兜底"""
    rows = _query("SELECT * FROM api_keys WHERE enabled = 1 ORDER BY id LIMIT 1")
    if not rows:
        return None
    r = rows[0]
    return {"name": r["name"], "base_url": r["base_url"], "api_key": r["api_key"], "model": r["model"]}


# ---------- 设置 ----------
def get_settings():
    rows = _query("SELECT * FROM settings")
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        out[r["k"]] = r["v"]
    return out


def set_settings(d):
    with WRITE_LOCK:
        c = _conn()
        try:
            for k, v in d.items():
                if k in DEFAULT_SETTINGS:
                    c.execute("INSERT OR REPLACE INTO settings(k, v) VALUES (?, ?)", (k, str(v)))
            c.commit()
        finally:
            c.close()
