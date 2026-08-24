# -*- coding: utf-8 -*-
"""Novel2Drama 本地 Web 工作台：小说 -> AI 短剧/漫剧剧本

零第三方依赖，Python 标准库实现。运行：
    python server.py
然后浏览器打开 http://localhost:8000
"""

import base64
import datetime
import http.cookies
import json
import mimetypes
import os
import secrets
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import analyze
import db
import memory
from llm import LLMError, chat
from sop import build_prompt, build_score_prompt

# 打包成 exe 后：静态资源从 PyInstaller 解压目录读取；数据库写入 exe 同目录（见 db.py）
if getattr(sys, "frozen", False):
    BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.path.join(BASE_DIR, "data")
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")  # 旧版 JSON 历史，仅用于首次导入
PORT = int(os.environ.get("PORT", "8000"))
HISTORY_LOCK = threading.Lock()  # 兼容旧锁（db 内部已有写锁，此锁用于导入/清理等一次性操作）

MAX_CONTEXT = 12000  # 阶段2及以上上下文的截断上限（防止超长拆解结果溢出）
MERGE_MAX_CHARS = 30000  # 阶段1全局合并时送入 LLM 的分块结果上限

# 全局进度状态：生成/评分过程中逐步更新，前端通过 /api/progress 轮询
PROGRESS = {"running": False, "stage": None, "message": "", "percent": 0}


def set_progress(stage=None, message="", percent=0, running=True):
    PROGRESS.update(stage=stage, message=message, percent=percent, running=running)


# ---------- 生成记录持久化（历史）：SQLite 薄封装 ----------
def load_history(owner=None):
    """兼容旧签名：无 owner 时返回全部（管理端用）"""
    return db.history_list(owner)


def save_history(items):  # 兼容旧调用（新代码不再直接使用）
    return items


def history_meta(item):
    return item


def task_summary(task):
    """把断点任务状态压成前端卡片所需的摘要"""
    out = {"stage1": "", "stage2": "", "stage3": "", "stage4": "", "score": "", "episodes": {"done": 0, "total": 0, "failed": 0}}
    for s in ("stage1", "stage2", "stage3", "stage4", "score"):
        st = (task or {}).get(s) or {}
        if st.get("state"):
            out[s] = st.get("state")
    st2 = (task or {}).get("stage2") or {}
    eps = st2.get("episodes") or {}
    if eps:
        vals = list(eps.values())
        out["episodes"] = {
            "done": vals.count("done"),
            "total": len(vals),
            "failed": vals.count("failed"),
        }
        out["stage2"] = "partial"
        if vals and all(v == "done" for v in vals):
            out["stage2"] = "done"
        if vals and all(v == "failed" for v in vals):
            out["stage2"] = "failed"
    return out


def upsert_history(items, owner="admin"):
    return db.history_upsert(owner, items)


def unique_source_name(owner, base, occupied=None):
    """记录名去重：历史中已存在同名记录时追加日期后缀；仍冲突则精确到时分秒。occupied 用于同一批内去重。"""
    occupied = occupied or set()
    if owner and db.history_exists(owner, base) or base in occupied:
        cand = base + "_" + datetime.datetime.now().strftime("%Y%m%d")
        if (not owner or not db.history_exists(owner, cand)) and cand not in occupied:
            return cand
        cand2 = cand + "_" + datetime.datetime.now().strftime("%H%M%S")
        while cand2 in occupied:
            cand2 += "_x"
        return cand2
    return base


def _checkpoint_stage2(gen_key, gen_source, gen_task, episodes_map, ep_no, ep_state, owner="admin"):
    db.history_checkpoint_stage2(owner, gen_key, gen_source, episodes_map, ep_no, ep_state)


def _save_task_field(user, gen_key, gen_source, **fields):
    """局部写入 history.task 的指定字段（director/plan 等），不触碰 stages 与结果。"""
    db.history_set_task(user["username"], gen_key, gen_source, **fields)


def _extract_plan_item(plan, ep_no):
    """从分集大纲文本中提取第 ep_no 集条目（标题/剧情范围/核心事件/钩子/改编要点）。"""
    plan = (plan or "").strip()
    if not plan:
        return ""
    pat = re.compile(r"(?m)^#{0,4}\s*第%s集[:：]?[^\n]*\n" % ep_no)
    m = pat.search(plan)
    if not m:
        return ""
    start = m.start()
    nxt = re.compile(r"(?m)^#{0,4}\s*第%d集[:：]?" % (ep_no + 1))
    nxtm = nxt.search(plan, start + len(m.group(0)))
    end = nxtm.start() if nxtm else len(plan)
    return plan[start:end].strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 静默日志
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _serve_file(self, path, ctype):
        if not os.path.isfile(path):
            self._send(404, json.dumps({"error": "not found"}))
            return
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

    # ---------- 认证辅助 ----------
    def _cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        try:
            c = http.cookies.SimpleCookie(raw)
            m = c.get("n2d_token")
            return m.value if m else None
        except Exception:  # noqa: BLE001
            return None

    def _admin_cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        try:
            c = http.cookies.SimpleCookie(raw)
            m = c.get("n2d_admin")
            return m.value if m else None
        except Exception:  # noqa: BLE001
            return None

    def _current_user(self):
        return db.get_session_user(self._cookie_token())

    def _require_user(self):
        u = self._current_user()
        if not u:
            self._send(401, json.dumps({"error": "需要登录后使用", "code": "login_required"}, ensure_ascii=False))
            return None
        if u["banned"]:
            self._send(403, json.dumps({"error": "账号已被封禁", "code": "banned"}, ensure_ascii=False))
            return None
        return u

    def _require_admin(self):
        """后台管理：暂不校验账号/密码，进入后台即视为管理员（后续接入账号体系时再收紧）"""
        return {"id": 0, "username": "admin"}

    def _auth_cookie_header(self, token):
        return "n2d_token=%s; Path=/; HttpOnly; Max-Age=%d" % (token, 7 * 24 * 3600)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._serve_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
        elif path == "/admin":
            self._serve_file(os.path.join(STATIC_DIR, "admin.html"), "text/html; charset=utf-8")
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
            ctype = mimetypes.guess_type(rel)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            self._serve_file(os.path.join(STATIC_DIR, rel), ctype)
        elif path == "/api/progress":
            self._handle_progress()
        elif path == "/api/auth/me":
            self._handle_auth_me()
        elif path == "/api/admin/check":
            self._handle_admin_check()
        elif path == "/api/history":
            self._handle_history_list()
        elif path == "/api/admin/users":
            self._handle_admin_users()
        elif path == "/api/admin/invites":
            self._handle_admin_invites()
        elif path == "/api/admin/logs":
            self._handle_admin_logs()
        elif path == "/api/admin/keys":
            self._handle_admin_keys()
        elif path == "/api/admin/settings":
            self._handle_admin_settings()
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/analyze-files":
            self._handle_analyze_files()
        elif path == "/api/analyze-text":
            self._handle_analyze_text()
        elif path == "/api/generate":
            self._handle_generate()
        elif path == "/api/score":
            self._handle_score()
        elif path == "/api/test-key":
            self._handle_test_key()
        elif path == "/api/history/save":
            self._handle_history_save()
        elif path == "/api/history/load":
            self._handle_history_load()
        elif path == "/api/history/delete":
            self._handle_history_delete()
        elif path == "/api/auth/register":
            self._handle_auth_register()
        elif path == "/api/auth/login":
            self._handle_auth_login()
        elif path == "/api/auth/logout":
            self._handle_auth_logout()
        elif path == "/api/auth/change-password":
            self._handle_auth_change_password()
        elif path == "/api/admin/login":
            self._handle_admin_login()
        elif path == "/api/admin/logout":
            self._handle_admin_logout()
        elif path == "/api/admin/password":
            self._handle_admin_password()
        elif path == "/api/admin/users":
            self._handle_admin_users_post()
        elif path == "/api/admin/invites":
            self._handle_admin_invites_post()
        elif path == "/api/admin/keys":
            self._handle_admin_keys_post()
        elif path == "/api/admin/settings":
            self._handle_admin_settings_post()
        else:
            self._send(404, json.dumps({"error": "not found"}))

    # ---------- 文件分析：解析 + 自动识别顺序 ----------
    def _handle_analyze_files(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        files = body.get("files") or []
        if not files:
            self._send(400, json.dumps({"error": "未收到文件"}))
            return
        if len(files) > analyze.MAX_FILES:
            self._send(400, json.dumps({"error": "单次最多 %d 个文件" % analyze.MAX_FILES}))
            return
        parsed = []
        for f in files:
            orig = f.get("name", "unnamed")
            try:
                raw = base64.b64decode(f.get("base64", ""))
                text = analyze.parse_file(orig, raw)
            except Exception as e:  # noqa: BLE001
                self._send(400, json.dumps({"error": "文件解析失败 [%s]: %s" % (orig, e)}, ensure_ascii=False))
                return
            chapters = analyze.detect_chapters(text)
            char_count, hanzi_count = analyze.count_text(text)
            parsed.append({
                "orig": orig, "text": text, "char_count": char_count,
                "hanzi_count": hanzi_count, "chapter_count": len(chapters),
                "chapters": [{"no": no, "title": title} for no, title, _, _ in chapters],
            })
        # 自动识别顺序：按文件名自然排序（数字感知）
        parsed.sort(key=lambda x: analyze.natural_key(x["orig"]))
        # 记录名去重：历史/同批重名时追加日期后缀
        user = self._current_user()
        owner = user["username"] if user else None
        items = []
        occupied = set()
        records = []
        for i, it in enumerate(parsed, 1):
            if owner:
                uniq = unique_source_name(owner, it["orig"], occupied)
                occupied.add(uniq)
            else:
                uniq = it["orig"]
            items.append({
                "name": uniq, "key": uniq, "text": it["text"],
                "char_count": it["char_count"], "hanzi_count": it["hanzi_count"],
                "chapter_count": it["chapter_count"], "chapters": it["chapters"],
                "order": i,
            })
            records.append({
                "key": uniq, "source_name": uniq, "char_count": it["char_count"],
                "chapter_count": it["chapter_count"], "source_text": it["text"],
                "results": {}, "task": {},
            })
        if owner and records:
            db.history_upsert(owner, records)
        self._send(200, json.dumps({"files": items}, ensure_ascii=False))

    # ---------- 文本分析：字数不限，自动识别章节 ----------
    def _handle_analyze_text(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        text = (body.get("text") or "").strip()
        if not text:
            self._send(400, json.dumps({"error": "文本为空"}))
            return
        chapters = analyze.detect_chapters(text)
        char_count, hanzi_count = analyze.count_text(text)
        user = self._current_user()
        name = "text"
        if user:
            name = unique_source_name(user["username"], "text")
            db.history_upsert(user["username"], [{
                "key": name, "source_name": name, "char_count": char_count,
                "chapter_count": len(chapters), "source_text": text,
                "results": {}, "task": {},
            }])
        self._send(200, json.dumps({
            "name": name,
            "char_count": char_count,
            "hanzi_count": hanzi_count,
            "chapter_count": len(chapters),
            "chapters": [{"no": no, "title": title} for no, title, _, _ in chapters],
        }, ensure_ascii=False))

    # ---------- 生成：阶段1自动分块，长文本自动合并 ----------
    def _handle_generate(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        stage = str(body.get("stage", ""))
        if stage not in ("0", "1", "1p", "2", "3", "4"):
            self._send(400, json.dumps({"error": "stage must be 0/1/1p/2/3/4"}))
            return

        # 断点续跑元信息：来源 key 与前端维护的任务状态（可选，缺省时不做逐集落盘）
        gen_key = body.get("key") or ""
        gen_source = body.get("source_name") or gen_key
        gen_task = body.get("task") or {}

        settings = db.get_settings()
        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

        # 用户未自填 Key 时使用服务端集中配置的默认 Key
        if not api_key:
            srv = db.default_api_key()
            if srv:
                base_url, api_key, model = srv["base_url"], srv["api_key"], srv["model"]

        if not api_key:
            self._send(400, json.dumps({"error": "未配置 API Key：请在后台管理中配置，或在右上角自行填写"}))
            return
        if not base_url or not model:
            self._send(400, json.dumps({"error": "API 地址或模型名不能为空"}))
            return

        def charge(cost, reason):
            if settings.get("enable_credits", "0") != "1":
                return True
            if cost <= 0:
                return True
            if not db.charge_credits(user["id"], cost, reason):
                self._send(402, json.dumps({
                    "error": "积分不足（需要 %d 分，当前 %d 分）" % (cost, user["credits"]),
                    "code": "no_credits",
                    "need": cost,
                    "credits": user["credits"],
                }, ensure_ascii=False))
                return False
            user["credits"] = db.get_user_by_id(user["id"])["credits"]
            return True

        def call(prompt):
            messages = [
                {"role": "system", "content": "你是专业的 AI 短剧/漫剧创作专家，输出严谨的 Markdown 内容，不要输出与任务无关的说明。"},
                {"role": "user", "content": prompt},
            ]
            return chat(base_url, api_key, model, messages)

        try:
            warning = None
            set_progress(stage=stage, message="准备生成阶段 %s…" % stage, percent=5)
            if stage == "0":
                novel_name = body.get("novel_name") or gen_source or "未命名"
                user_notes = body.get("user_notes") or ""
                if not charge(int(settings.get("cost_stage0", "0")), "导演指令卡"):
                    return
                set_progress(stage=stage, message="生成导演指令卡…", percent=20)
                content = call(build_prompt("0", {"novel_name": novel_name, "user_notes": user_notes}))
                if gen_key:
                    _save_task_field(user, gen_key, gen_source, director=content)
                set_progress(stage=stage, message="导演指令卡生成完成", percent=100)
                self._send(200, json.dumps({"stage": stage, "content": content}, ensure_ascii=False))
                return
            if stage == "1":
                text = (body.get("novel_text") or "").strip()
                if not text:
                    set_progress(running=False)
                    self._send(400, json.dumps({"error": "请提供小说文本"}))
                    return
                if not charge(int(settings.get("cost_stage1", "2")), "阶段1拆解"):
                    return
                chunks = analyze.chunk_text(text)
                total = len(chunks)
                if total == 1:
                    set_progress(stage=stage, message="阶段1 拆解中…", percent=20)
                    content = call(build_prompt("1", {"novel_text": chunks[0]}))
                    set_progress(stage=stage, message="阶段1 拆解完成", percent=100)
                else:
                    # 分块并发 2 路生成，失败块回退串行重试一次
                    parts = [None] * total
                    failed = []

                    def gen_chunk(i):
                        return i, call(build_prompt("1", {"novel_text": chunks[i - 1]}))

                    with ThreadPoolExecutor(max_workers=2) as pool:
                        futs = {pool.submit(gen_chunk, i): i for i in range(1, total + 1)}
                        done_cnt = 0
                        for fut in as_completed(futs):
                            i = futs[fut]
                            try:
                                parts[i - 1] = fut.result()[1]
                            except LLMError:
                                failed.append(i)
                            done_cnt += 1
                            set_progress(stage=stage, message="阶段1 拆解 · 分块 %d/%d" % (done_cnt, total), percent=int(20 + done_cnt / total * 75))
                    for i in failed:
                        set_progress(stage=stage, message="阶段1 拆解 · 重试分块 %d/%d" % (i, total), percent=int(20 + i / total * 75))
                        parts[i - 1] = call(build_prompt("1", {"novel_text": chunks[i - 1]}))
                    raw_parts = "\n\n---\n\n".join("### 分块 %d/%d\n\n%s" % (i, total, parts[i - 1]) for i in range(1, total + 1))
                    # 全局合并：把各分块的局部拆解按同一框架聚合为一份全局四要素，并给出推荐分集；失败则保留分块拼接
                    set_progress(stage=stage, message="阶段1 汇总全局拆解…", percent=97)
                    try:
                        chapter_count = len(analyze.detect_chapters(text))
                        merged = call(build_prompt("1m", {
                            "chunk_results": raw_parts[:MERGE_MAX_CHARS],
                            "chapter_count": chapter_count,
                        })).strip()
                        content = merged if merged else raw_parts
                        warning = "文本较长，已切为 %d 块拆解并汇总为一份全局拆解" % total
                    except LLMError:
                        content = raw_parts
                        warning = "文本较长，已切为 %d 块拆解并合并；全局汇总失败，已保留分块结果" % total
                    set_progress(stage=stage, message="阶段1 拆解完成（%d 块已汇总）" % total, percent=100)
            elif stage == "1p":
                # 分集大纲规划：基于阶段1全局拆解制定全剧分集大纲（每集含剧情范围/核心事件/钩子/改编要点）
                if not charge(int(settings.get("cost_stage1p", "0")), "分集大纲规划"):
                    return
                context_src = (body.get("context") or "").strip()
                if not context_src:
                    set_progress(running=False)
                    self._send(400, json.dumps({"error": "请先完成阶段 1 拆解"}))
                    return
                try:
                    episode_count = int(body.get("episode_count") or 10)
                except (TypeError, ValueError):
                    episode_count = 10
                episode_count = max(1, min(99, episode_count))
                chapter_count = len(analyze.detect_chapters(body.get("novel_text") or ""))
                set_progress(stage=stage, message="规划分集大纲…", percent=20)
                content = call(build_prompt("1p", {
                    "setting_pack": context_src[:MERGE_MAX_CHARS],
                    "episode_count": episode_count,
                    "chapter_count": chapter_count,
                }))
                if gen_key:
                    _save_task_field(user, gen_key, gen_source, plan=content)
                set_progress(stage=stage, message="分集大纲规划完成", percent=100)
                self._send(200, json.dumps({"stage": stage, "content": content}, ensure_ascii=False))
                return
            else:
                context = body.get("context") or ""
                if len(context) > MAX_CONTEXT:
                    context = context[:MAX_CONTEXT]
                    warning = "上一步结果过长，已截取前 %d 字生成" % MAX_CONTEXT
                stage_names = {"2": "剧本", "3": "分镜", "4": "提示词"}

                # 阶段2 多集模式：按章节边界切集，逐集生成剧本
                if stage == "2" and (body.get("novel_text") or "").strip():
                    novel_text = (body.get("novel_text") or "").strip()
                    try:
                        episode_count = int(body.get("episode_count") or 10)
                    except (TypeError, ValueError):
                        episode_count = 10
                    episode_select = body.get("episode_select") or ""
                    eps = analyze.split_episodes(novel_text, episode_count)
                    if not eps:
                        set_progress(running=False)
                        self._send(400, json.dumps({"error": "小说文本为空，无法切分集数"}))
                        return
                    selected = analyze.parse_episode_select(episode_select, len(eps))
                    total = len(selected)
                    if not charge(int(settings.get("cost_stage2_per_ep", "2")) * total, "阶段2剧本 ×%d集" % total):
                        return
                    try:
                        concurrency = int(body.get("concurrency") or 3)
                    except (TypeError, ValueError):
                        concurrency = 3
                    concurrency = max(1, min(8, concurrency))
                    # 前情提要：补跑/重跑某集时，携带最近已完成的上一集剧本（取结尾部分），避免剧情衔接断裂
                    existing_episodes = body.get("existing_episodes") or []
                    # 导演指令与分集大纲：优先用前端传入，其次用断点已缓存值；大纲缺失时自动规划一次并缓存
                    task_meta = {}
                    if gen_key:
                        _row = db.history_get(gen_key)
                        if _row and _row["task"]:
                            try:
                                task_meta = json.loads(_row["task"])
                            except Exception:  # noqa: BLE001
                                task_meta = {}
                    director = (body.get("director") or "").strip() or (task_meta.get("director") or "")
                    plan = (body.get("plan") or "").strip() or (task_meta.get("plan") or "")
                    if not plan and (body.get("auto_plan") or "1") != "0":
                        try:
                            set_progress(stage=stage, message="自动规划分集大纲…", percent=5)
                            plan = call(build_prompt("1p", {
                                "setting_pack": (context or "")[:MERGE_MAX_CHARS],
                                "episode_count": episode_count,
                                "chapter_count": len(analyze.detect_chapters(novel_text)),
                            }))
                            if gen_key:
                                _save_task_field(user, gen_key, gen_source, plan=plan)
                        except LLMError:
                            plan = ""
                    existing_map = {}
                    for e in existing_episodes:
                        no = e.get("no")
                        if no and e.get("content"):
                            existing_map[int(no)] = e["content"]
                    PREV_TAIL = 3000
                    memory_enabled = settings.get("memory_enabled", "1") == "1"
                    # 预构建各集参数（主线程内完成截断与提示）
                    tasks = []
                    truncated = []
                    mem_failed = []
                    for idx, ep_no in enumerate(selected, 1):
                        _, ep_title, s, e = eps[ep_no - 1]
                        seg = "\n".join(novel_text.splitlines()[s:e + 1])
                        if len(seg) > MAX_CONTEXT:
                            seg = seg[:MAX_CONTEXT]
                            truncated.append(ep_no)
                        prev_no = max((n for n in existing_map if n < ep_no), default=None)
                        prev_episode_block = ""
                        if prev_no is not None:
                            prev_tail = existing_map[prev_no][-PREV_TAIL:]
                            prev_episode_block = ("\n\n前情提要（上一集已生成剧本第%d集，请衔接其人物状态、剧情走向与叙事风格，避免与已生成内容脱节）：\n%s" % (prev_no, prev_tail))
                        # 剧集记忆：读取 ep-1..ep-(ep_no-1) 的结构化记忆（角色状态/剧情推进/钩子台账/文风偏好）
                        memory_block = ""
                        if memory_enabled:
                            memory_block = memory.load_memory_block(gen_source, ep_no)
                            if memory_block:
                                memory_block = "\n\n项目记忆（第 1 至 %d 集已发生剧情与角色状态，用于保持全剧连续性）：\n%s" % (ep_no - 1, memory_block)
                        payload = {
                            "episode_no": ep_no,
                            "episode_title": body.get("episode_title") or ("第%d集" % ep_no),
                            "tik_duration": body.get("tik_duration", 3),
                            "scene_limit": body.get("scene_limit", 5),
                            "context": context,
                            "novel_segment": seg,
                            "prev_episode_block": prev_episode_block,
                            "memory_block": memory_block,
                            "director": director,
                            "episode_plan": _extract_plan_item(plan, ep_no) or "（未提供本集大纲，请按剧情自然推进）",
                        }
                        tasks.append((ep_no, payload))
                    if truncated:
                        warning = "第 %s 集原文过长，已截取前 %d 字" % ("、".join(map(str, truncated)), MAX_CONTEXT)

                    # 并发生成各集剧本，单集失败隔离：失败集标记 error，不中断整体
                    episodes_map = {}
                    done_cnt = 0

                    def gen_episode(payload):
                        content = call(build_prompt("2", payload))
                        # 成功生成后提取本集结构化记忆（角色状态/剧情/钩子/文风），供后续集注入保持连续性
                        if memory_enabled and content:
                            ep_no = payload.get("episode_no")
                            if ep_no is not None and not memory.extract_episode_memory(call, gen_source, ep_no, content):
                                mem_failed.append(ep_no)
                        return content

                    with ThreadPoolExecutor(max_workers=concurrency) as pool:
                        futs = {pool.submit(gen_episode, payload): ep_no for ep_no, payload in tasks}
                        for fut in as_completed(futs):
                            ep_no = futs[fut]
                            try:
                                content = fut.result()
                                episodes_map[ep_no] = {"no": ep_no, "content": content}
                                ep_state = "done"
                            except LLMError as e:
                                episodes_map[ep_no] = {"no": ep_no, "content": "", "error": str(e)}
                                ep_state = "failed"
                            done_cnt += 1
                            set_progress(stage=stage, message="阶段2 剧本 · 完成 %d/%d 集" % (done_cnt, total), percent=int(10 + done_cnt / total * 85))
                            if gen_key:
                                # 断点续跑：每完成一集立即落盘（结果 + 任务状态），崩溃/重启不丢已完成集
                                _checkpoint_stage2(gen_key, gen_source, gen_task, episodes_map, ep_no, ep_state, owner=user["username"])
                    episodes = [episodes_map[ep_no] for ep_no, _ in tasks]
                    failed_eps = [e["no"] for e in episodes if e.get("error")]
                    if failed_eps:
                        warning = (warning + "；" if warning else "") + "第 %s 集生成失败，可在「生成集数」中填入集号单独重试" % "、".join(map(str, failed_eps))
                    if mem_failed:
                        warning = (warning + "；" if warning else "") + "第 %s 集记忆提取失败（不影响剧本，可稍后重新生成该集补记）" % "、".join(map(str, sorted(set(mem_failed))))
                    set_progress(stage=stage, message="阶段2 剧本生成完成（%d 集%s）" % (total, "，%d 集失败" % len(failed_eps) if failed_eps else ""), percent=100)
                    resp = {"stage": stage, "episodes": episodes, "episode_count": len(eps)}
                    if warning:
                        resp["warning"] = warning
                    self._send(200, json.dumps(resp, ensure_ascii=False))
                    return

                cost_key = {"2": "cost_stage2_per_ep", "3": "cost_stage3", "4": "cost_stage4"}[stage]
                if not charge(int(settings.get(cost_key, "1")), "阶段%s生成" % stage):
                    return
                set_progress(stage=stage, message="正在生成阶段 %s（%s）…" % (stage, stage_names.get(stage, "")), percent=20)
                gen_payload = dict(body, context=context)
                if stage == "4":
                    gen_payload["asset_cards"] = body.get("asset_cards") or ""
                content = call(build_prompt(stage, gen_payload))
                set_progress(stage=stage, message="阶段 %s 生成完成" % stage, percent=100)

            resp = {"stage": stage, "content": content}
            if warning:
                resp["warning"] = warning
            self._send(200, json.dumps(resp, ensure_ascii=False))
        except LLMError as e:
            set_progress(running=False)
            self._send(502, json.dumps({"error": "LLM 调用失败: " + str(e)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            set_progress(running=False)
            self._send(500, json.dumps({"error": "服务器错误: " + str(e)}, ensure_ascii=False))

    # ---------- 剧本评分 ----------
    def _handle_score(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        script = (body.get("script") or "").strip()
        if not script:
            self._send(400, json.dumps({"error": "剧本内容为空"}))
            return

        settings = db.get_settings()
        cost = int(settings.get("cost_score", "1"))
        if cost > 0 and not db.charge_credits(user["id"], cost, "剧本评分"):
            u = db.get_user_by_id(user["id"])
            self._send(402, json.dumps({
                "error": "积分不足（需要 %d 分，当前 %d 分）" % (cost, u["credits"]),
                "code": "no_credits", "need": cost, "credits": u["credits"],
            }, ensure_ascii=False))
            return

        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

        if not api_key:
            srv = db.default_api_key()
            if srv:
                base_url, api_key, model = srv["base_url"], srv["api_key"], srv["model"]

        if not api_key:
            self._send(400, json.dumps({"error": "未配置 API Key：请在后台管理中配置，或在右上角自行填写"}))
            return

        try:
            set_progress(stage="score", message="剧本评分中…", percent=20)
            messages = [
                {"role": "system", "content": "你是资深短剧制片人与编剧导师，评分客观、犀利、可执行。"},
                {"role": "user", "content": build_score_prompt({"script": script})},
            ]
            content = chat(base_url, api_key, model, messages)
            set_progress(stage="score", message="评分完成", percent=100)
            self._send(200, json.dumps({"content": content}, ensure_ascii=False))
        except LLMError as e:
            set_progress(running=False)
            self._send(502, json.dumps({"error": "LLM 调用失败: " + str(e)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            set_progress(running=False)
            self._send(500, json.dumps({"error": "服务器错误: " + str(e)}, ensure_ascii=False))

    # ---------- 生成记录（历史）持久化：按登录用户隔离 ----------
    def _handle_history_list(self):
        u = self._current_user()
        owner = u["username"] if u else "__guest__"
        hist = db.history_list(owner)
        self._send(200, json.dumps({"items": hist}, ensure_ascii=False))

    def _handle_history_save(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        items = body.get("items") or []
        metas = db.history_upsert(user["username"], items)
        self._send(200, json.dumps({"items": metas}, ensure_ascii=False))

    def _handle_history_load(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        key = body.get("key", "")
        item = db.history_get(key)
        if not item or item["owner"] != user["username"]:
            self._send(200, json.dumps({"item": None}, ensure_ascii=False))
            return
        stages = {}
        try:
            stages = json.loads(item["stages"]) if item["stages"] else {}
        except Exception:  # noqa: BLE001
            stages = {}
        task = {}
        try:
            task = json.loads(item["task"]) if item["task"] else {}
        except Exception:  # noqa: BLE001
            task = {}
        self._send(200, json.dumps({
            "item": {
                "key": item["key"],
                "source_name": item["source_name"] or "",
                "char_count": item["char_count"] or 0,
                "chapter_count": item["chapter_count"] or 0,
                "source_text": item["source_text"] or "",
                "created_at": item["created_at"] or "",
                "updated_at": item["updated_at"] or "",
                "stages": stages,
                "task": task,
            }
        }, ensure_ascii=False))

    def _handle_history_delete(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        key = body.get("key", "")
        db.history_delete(key, owner=user["username"])
        self._send(200, json.dumps({"items": db.history_list(user["username"])}, ensure_ascii=False))

    # ---------- 查询生成进度 ----------
    def _handle_progress(self):
        self._send(200, json.dumps(PROGRESS, ensure_ascii=False))

    # ---------- 测试 API Key 是否可用 ----------
    def _handle_test_key(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

        # 未自填 Key 时测服务端默认 Key
        if not api_key:
            srv = db.default_api_key()
            if srv:
                base_url, api_key, model = srv["base_url"], srv["api_key"], srv["model"]

        if not api_key:
            self._send(400, json.dumps({"error": "API Key 为空"}))
            return
        if not base_url or not model:
            self._send(400, json.dumps({"error": "API 地址或模型名不能为空"}))
            return

        try:
            set_progress(stage="test", message="正在测试 API Key 连接…", percent=20)
            messages = [
                {"role": "system", "content": "You are a helpful assistant. Reply with exactly: OK"},
                {"role": "user", "content": "ping"},
            ]
            # 测试用短超时，避免误以为卡死
            reply = chat(base_url, api_key, model, messages, timeout=30)
            set_progress(stage="test", message="连接成功", percent=100)
            self._send(200, json.dumps({"ok": True, "model": model, "reply": reply.strip()[:100]}, ensure_ascii=False))
        except LLMError as e:
            set_progress(running=False)
            self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            set_progress(running=False)
            self._send(200, json.dumps({"ok": False, "error": "服务器错误: " + str(e)}, ensure_ascii=False))

    # ---------- 认证：注册 / 登录 / 登出 / 当前用户 / 改密 ----------
    def _handle_auth_me(self):
        u = self._current_user()
        if not u:
            self._send(200, json.dumps({"user": None}, ensure_ascii=False))
            return
        self._send(200, json.dumps({"user": db.public_user(u)}, ensure_ascii=False))

    # ---------- 后台管理：独立管理密码会话 ----------
    def _admin_cookie_header(self, token):
        return "n2d_admin=%s; Path=/; HttpOnly; Max-Age=%d" % (token, 7 * 24 * 3600)

    def _handle_admin_check(self):
        self._send(200, json.dumps({"ok": True}, ensure_ascii=False))

    def _handle_admin_login(self):
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        password = body.get("password") or ""
        if not db.verify_admin_password(password):
            self._send(401, json.dumps({"error": "管理密码错误"}))
            return
        token = secrets.token_hex(32)
        db.set_admin_token(token)
        self._send_with_cookie({"ok": True}, admin_token=token)

    def _handle_admin_logout(self):
        db.set_admin_token("")
        self._send_with_cookie({"ok": True}, clear_admin=True)

    def _handle_admin_password(self):
        admin = self._require_admin()
        if not admin:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        old = body.get("old_password") or ""
        new = body.get("new_password") or ""
        if not db.verify_admin_password(old):
            self._send(401, json.dumps({"error": "原管理密码错误"}))
            return
        if len(new) < 6:
            self._send(400, json.dumps({"error": "新密码至少 6 位"}))
            return
        db.set_admin_pass_hash(new)
        # 修改密码后使旧会话失效
        db.set_admin_token("")
        self._send(200, json.dumps({"ok": True}, ensure_ascii=False))

    def _send_with_cookie(self, data, token=None, clear=False, admin_token=None, clear_admin=False):
        """token/clear 操作 n2d_token（用户会话）；admin_token/clear_admin 操作 n2d_admin（后台会话）"""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        cookies = []
        if clear:
            cookies.append("n2d_token=; Path=/; HttpOnly; Max-Age=0")
        elif token:
            cookies.append(self._auth_cookie_header(token))
        if clear_admin:
            cookies.append("n2d_admin=; Path=/; HttpOnly; Max-Age=0")
        elif admin_token:
            cookies.append(self._admin_cookie_header(admin_token))
        for ck in cookies:
            self.send_header("Set-Cookie", ck)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_auth_register(self):
        settings = db.get_settings()
        if settings.get("register_open", "1") != "1":
            self._send(403, json.dumps({"error": "注册已关闭，请联系管理员"}, ensure_ascii=False))
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        invite_code = (body.get("invite_code") or "").strip()
        if len(username) < 2 or len(username) > 20:
            self._send(400, json.dumps({"error": "用户名长度需 2-20 字符"}))
            return
        if len(password) < 6:
            self._send(400, json.dumps({"error": "密码至少 6 位"}))
            return
        if db.get_user_by_name(username):
            self._send(400, json.dumps({"error": "用户名已存在"}))
            return
        u = db.create_user(username, password, role="user")
        if not u:
            self._send(400, json.dumps({"error": "用户名已存在"}))
            return
        if settings.get("invite_required", "1") == "1":
            if not db.use_invite(invite_code, u["id"]):
                db._exec("DELETE FROM users WHERE id = ?", (u["id"],))
                self._send(400, json.dumps({"error": "邀请码无效或已被使用"}))
                return
        rc = int(settings.get("register_credits", "20") or 20)
        if rc > 0:
            db.add_credits(u["id"], rc, "注册赠送")
        u = db.get_user_by_id(u["id"])
        token = db.create_session(u["id"])
        self._send_with_cookie({"ok": True, "user": db.public_user(u)}, token=token)

    def _handle_auth_login(self):
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        u = db.get_user_by_name(username)
        if not u or not db.verify_password(password, u["password_hash"]):
            self._send(401, json.dumps({"error": "用户名或密码错误"}))
            return
        if u["banned"]:
            self._send(403, json.dumps({"error": "账号已被封禁"}))
            return
        token = db.create_session(u["id"])
        self._send_with_cookie({"ok": True, "user": db.public_user(u)}, token=token)

    def _handle_auth_logout(self):
        db.delete_session(self._cookie_token() or "")
        self._send_with_cookie({"ok": True}, clear=True)

    def _handle_auth_change_password(self):
        user = self._require_user()
        if not user:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        old = body.get("old_password") or ""
        new = body.get("new_password") or ""
        if not db.verify_password(old, user["password_hash"]):
            self._send(400, json.dumps({"error": "原密码错误"}))
            return
        if len(new) < 6:
            self._send(400, json.dumps({"error": "新密码至少 6 位"}))
            return
        db.set_user_password(user["id"], new)
        self._send(200, json.dumps({"ok": True}, ensure_ascii=False))

    # ---------- 后台管理：用户 / 邀请码 / 积分流水 / API Key / 站点设置 ----------
    def _handle_admin_users(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send(200, json.dumps({"users": [db.public_user(u) for u in db.list_users()]}, ensure_ascii=False))

    def _handle_admin_users_post(self):
        admin = self._require_admin()
        if not admin:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        action = body.get("action", "")
        uid = int(body.get("user_id") or 0)
        if action == "set_credits":
            db.set_user_credits(uid, int(body.get("credits") or 0), body.get("reason") or "管理员调整")
        elif action == "ban":
            db.set_user_banned(uid, True)
        elif action == "unban":
            db.set_user_banned(uid, False)
        elif action == "set_password":
            db.set_user_password(uid, body.get("password") or "")
        elif action == "delete":
            db.delete_user(uid)
        else:
            self._send(400, json.dumps({"error": "未知操作"}, ensure_ascii=False))
            return
        self._send(200, json.dumps({"users": [db.public_user(u) for u in db.list_users()]}, ensure_ascii=False))

    def _handle_admin_invites(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send(200, json.dumps({"invites": db.list_invites()}, ensure_ascii=False))

    def _handle_admin_invites_post(self):
        admin = self._require_admin()
        if not admin:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        action = body.get("action", "")
        if action == "create":
            codes = db.create_invite(admin["id"], int(body.get("count") or 1))
            self._send(200, json.dumps({"codes": codes, "invites": db.list_invites()}, ensure_ascii=False))
            return
        self._send(400, json.dumps({"error": "未知操作"}, ensure_ascii=False))

    def _handle_admin_logs(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send(200, json.dumps({"logs": db.credits_logs()}, ensure_ascii=False))

    def _mask_keys(self, keys):
        for k in keys:
            kk = k["api_key"] or ""
            k["api_key_masked"] = (kk[:6] + "..." + kk[-4:]) if len(kk) > 12 else "***"
            k["api_key"] = ""
        return keys

    def _handle_admin_keys(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send(200, json.dumps({"keys": self._mask_keys(db.list_api_keys())}, ensure_ascii=False))

    def _handle_admin_keys_post(self):
        admin = self._require_admin()
        if not admin:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        action = body.get("action", "")
        if action == "add":
            name = (body.get("name") or "默认").strip()
            base_url = (body.get("base_url") or "").strip()
            api_key = (body.get("api_key") or "").strip()
            model = (body.get("model") or "").strip()
            if not base_url or not api_key or not model:
                self._send(400, json.dumps({"error": "地址 / Key / 模型不能为空"}))
                return
            db.add_api_key(name, base_url, api_key, model)
        elif action == "enable":
            db.set_api_key_enabled(int(body.get("key_id") or 0), True)
        elif action == "disable":
            db.set_api_key_enabled(int(body.get("key_id") or 0), False)
        elif action == "delete":
            db.delete_api_key(int(body.get("key_id") or 0))
        else:
            self._send(400, json.dumps({"error": "未知操作"}, ensure_ascii=False))
            return
        self._send(200, json.dumps({"keys": self._mask_keys(db.list_api_keys())}, ensure_ascii=False))

    def _handle_admin_settings(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send(200, json.dumps({"settings": db.get_settings()}, ensure_ascii=False))

    def _handle_admin_settings_post(self):
        admin = self._require_admin()
        if not admin:
            return
        try:
            body = self._read_json()
        except Exception:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request"}, ensure_ascii=False))
            return
        db.set_settings(body.get("settings") or {})
        self._send(200, json.dumps({"settings": db.get_settings()}, ensure_ascii=False))


def start_server():
    """启动 HTTP 服务（后台线程），返回 httpd 实例。供桌面端同进程调用。"""
    db.init_db()  # 建表 + 默认管理员 + 默认设置
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def stop_server(httpd):
    """停止由 start_server 启动的服务。"""
    if httpd is None:
        return
    try:
        httpd.shutdown()
        httpd.server_close()
    except Exception:  # noqa: BLE001
        pass


def main():
    httpd = start_server()
    url = "http://127.0.0.1:%d" % PORT
    print("Novel2Drama 已启动: %s" % url)
    # 桌面管理端启动服务时设置 N2D_NO_BROWSER=1，避免自动弹出浏览器
    if os.environ.get("N2D_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        stop_server(httpd)
        print("\n已退出")


if __name__ == "__main__":
    main()
