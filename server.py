# -*- coding: utf-8 -*-
"""Novel2Drama 本地 Web 工作台：小说 -> AI 短剧/漫剧剧本

零第三方依赖，Python 标准库实现。运行：
    python server.py
然后浏览器打开 http://localhost:8000
"""

import json
import mimetypes
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from llm import LLMError, chat
from sop import build_prompt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
PORT = int(os.environ.get("PORT", "8000"))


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
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/generate":
            self._send(404, json.dumps({"error": "not found"}))
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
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

        try:
            prompt = build_prompt(stage, body)
            messages = [
                {"role": "system", "content": "你是专业的 AI 短剧/漫剧创作专家，输出严谨的 Markdown 内容，不要输出与任务无关的说明。"},
                {"role": "user", "content": prompt},
            ]
            content = chat(base_url, api_key, model, messages)
            self._send(200, json.dumps({"stage": stage, "content": content}, ensure_ascii=False))
        except LLMError as e:
            self._send(502, json.dumps({"error": "LLM 调用失败: " + str(e)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            self._send(500, json.dumps({"error": "服务器错误: " + str(e)}, ensure_ascii=False))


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
