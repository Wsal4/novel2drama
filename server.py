# -*- coding: utf-8 -*-
"""Novel2Drama 本地 Web 工作台：小说 -> AI 短剧/漫剧剧本

零第三方依赖，Python 标准库实现。运行：
    python server.py
然后浏览器打开 http://localhost:8000
"""

import base64
import datetime
import json
import mimetypes
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import analyze
from llm import LLMError, chat
from sop import build_prompt, build_score_prompt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.path.join(BASE_DIR, "data")
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
PORT = int(os.environ.get("PORT", "8000"))

MAX_CONTEXT = 12000  # 阶段2及以上上下文的截断上限（防止超长拆解结果溢出）

# 全局进度状态：生成/评分过程中逐步更新，前端通过 /api/progress 轮询
PROGRESS = {"running": False, "stage": None, "message": "", "percent": 0}


def set_progress(stage=None, message="", percent=0, running=True):
    PROGRESS.update(stage=stage, message=message, percent=percent, running=running)


# ---------- 生成记录持久化（历史） ----------
def load_history():
    if not os.path.isfile(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def save_history(items):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass


def history_meta(item):
    """历史记录的列表视图（不含完整 stages 正文，节省流量）"""
    stages = item.get("stages") or {}
    return {
        "key": item.get("key", ""),
        "source_name": item.get("source_name", ""),
        "char_count": item.get("char_count", 0),
        "chapter_count": item.get("chapter_count", 0),
        "created_at": item.get("created_at", ""),
        "updated_at": item.get("updated_at", ""),
        "has": {"stage%d" % i: bool(stages.get("stage%d" % i)) for i in range(1, 5)} | {"score": bool(stages.get("score"))},
    }


def upsert_history(items):
    """按 key 覆盖式保存多条记录，返回最新列表视图（updated_at 倒序）"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    hist = load_history()
    by_key = {h.get("key"): h for h in hist}
    for it in items:
        key = it.get("key", "")
        if not key:
            continue
        old = by_key.get(key)
        if not old:
            old = {"key": key, "created_at": now}
        old["source_name"] = it.get("source_name", key)
        old["char_count"] = it.get("char_count", 0)
        old["chapter_count"] = it.get("chapter_count", 0)
        old["updated_at"] = now
        old["stages"] = it.get("results") or {}
        by_key[key] = old
    hist = sorted(by_key.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
    save_history(hist)
    return [history_meta(h) for h in hist]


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

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._serve_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
            ctype = mimetypes.guess_type(rel)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            self._serve_file(os.path.join(STATIC_DIR, rel), ctype)
        elif path == "/api/progress":
            self._handle_progress()
        elif path == "/api/history":
            self._handle_history_list()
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
        items = []
        for f in files:
            name = f.get("name", "unnamed")
            try:
                raw = base64.b64decode(f.get("base64", ""))
                text = analyze.parse_file(name, raw)
            except Exception as e:  # noqa: BLE001
                self._send(400, json.dumps({"error": "文件解析失败 [%s]: %s" % (name, e)}, ensure_ascii=False))
                return
            chapters = analyze.detect_chapters(text)
            char_count, hanzi_count = analyze.count_text(text)
            items.append({
                "name": name,
                "text": text,
                "char_count": char_count,
                "hanzi_count": hanzi_count,
                "chapter_count": len(chapters),
                "chapters": [{"no": no, "title": title} for no, title, _, _ in chapters],
            })
        # 自动识别顺序：按文件名自然排序（数字感知）
        items.sort(key=lambda x: analyze.natural_key(x["name"]))
        for i, it in enumerate(items, 1):
            it["order"] = i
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
        self._send(200, json.dumps({
            "char_count": char_count,
            "hanzi_count": hanzi_count,
            "chapter_count": len(chapters),
            "chapters": [{"no": no, "title": title} for no, title, _, _ in chapters],
        }, ensure_ascii=False))

    # ---------- 生成：阶段1自动分块，长文本自动合并 ----------
    def _handle_generate(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        stage = str(body.get("stage", ""))
        if stage not in ("1", "2", "3", "4"):
            self._send(400, json.dumps({"error": "stage must be 1-4"}))
            return

        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

        if not api_key:
            self._send(400, json.dumps({"error": "请先在右上角填写 API Key"}))
            return

        def call(prompt):
            messages = [
                {"role": "system", "content": "你是专业的 AI 短剧/漫剧创作专家，输出严谨的 Markdown 内容，不要输出与任务无关的说明。"},
                {"role": "user", "content": prompt},
            ]
            return chat(base_url, api_key, model, messages)

        try:
            warning = None
            set_progress(stage=stage, message="准备生成阶段 %s…" % stage, percent=5)
            if stage == "1":
                text = (body.get("novel_text") or "").strip()
                if not text:
                    set_progress(running=False)
                    self._send(400, json.dumps({"error": "请提供小说文本"}))
                    return
                chunks = analyze.chunk_text(text)
                total = len(chunks)
                if total == 1:
                    set_progress(stage=stage, message="阶段1 拆解中…", percent=20)
                    content = call(build_prompt("1", {"novel_text": chunks[0]}))
                    set_progress(stage=stage, message="阶段1 拆解完成", percent=100)
                else:
                    parts = []
                    for i, chunk in enumerate(chunks, 1):
                        set_progress(stage=stage, message="阶段1 拆解 · 分块 %d/%d" % (i, total), percent=int(20 + (i - 1) / total * 75))
                        parts.append("### 分块 %d/%d\n\n%s" % (i, total, call(build_prompt("1", {"novel_text": chunk}))))
                        set_progress(stage=stage, message="阶段1 拆解 · 分块 %d/%d" % (i, total), percent=int(20 + i / total * 75))
                    content = "\n\n---\n\n".join(parts)
                    warning = "文本较长，已自动切为 %d 块拆解并合并" % total
                    set_progress(stage=stage, message="阶段1 拆解完成（%d 块已合并）" % total, percent=100)
            else:
                context = body.get("context") or ""
                if len(context) > MAX_CONTEXT:
                    context = context[:MAX_CONTEXT]
                    warning = "上一步结果过长，已截取前 %d 字生成" % MAX_CONTEXT
                stage_names = {"2": "剧本", "3": "分镜", "4": "提示词"}
                set_progress(stage=stage, message="正在生成阶段 %s（%s）…" % (stage, stage_names.get(stage, "")), percent=20)
                content = call(build_prompt(stage, dict(body, context=context)))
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
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        script = (body.get("script") or "").strip()
        if not script:
            self._send(400, json.dumps({"error": "剧本内容为空"}))
            return

        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

        if not api_key:
            self._send(400, json.dumps({"error": "请先在右上角填写 API Key"}))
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

    # ---------- 生成记录（历史）持久化 ----------
    def _handle_history_list(self):
        hist = load_history()
        self._send(200, json.dumps({"items": [history_meta(h) for h in hist]}, ensure_ascii=False))

    def _handle_history_save(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        items = body.get("items") or []
        metas = upsert_history(items)
        self._send(200, json.dumps({"items": metas}, ensure_ascii=False))

    def _handle_history_load(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        key = body.get("key", "")
        item = next((h for h in load_history() if h.get("key") == key), None)
        if not item:
            self._send(200, json.dumps({"item": None}, ensure_ascii=False))
            return
        self._send(200, json.dumps({
            "item": {
                "key": item.get("key", ""),
                "source_name": item.get("source_name", ""),
                "char_count": item.get("char_count", 0),
                "chapter_count": item.get("chapter_count", 0),
                "created_at": item.get("created_at", ""),
                "updated_at": item.get("updated_at", ""),
                "stages": item.get("stages") or {},
            }
        }, ensure_ascii=False))

    def _handle_history_delete(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return
        key = body.get("key", "")
        hist = [h for h in load_history() if h.get("key") != key]
        save_history(hist)
        self._send(200, json.dumps({"items": [history_meta(h) for h in hist]}, ensure_ascii=False))

    # ---------- 查询生成进度 ----------
    def _handle_progress(self):
        self._send(200, json.dumps(PROGRESS, ensure_ascii=False))

    # ---------- 测试 API Key 是否可用 ----------
    def _handle_test_key(self):
        try:
            body = self._read_json()
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "bad request: " + str(e)}, ensure_ascii=False))
            return

        api = body.get("api") or {}
        base_url = api.get("base_url") or os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1")
        api_key = api.get("api_key") or os.environ.get("LLM_API_KEY", "")
        model = api.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")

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


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = "http://127.0.0.1:%d" % PORT
    print("Novel2Drama 已启动: %s" % url)
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")


if __name__ == "__main__":
    main()
