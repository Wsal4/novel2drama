# -*- coding: utf-8 -*-
"""
Novel2Drama 桌面管理端
双击本文件即可启动后端服务并打开可视化管理界面（零第三方依赖，仅用 Python 标准库）。

特性：
- 启动时自动拉起 server.py（无控制台黑窗），服务运行于 127.0.0.1:8000
- 内嵌后端管理界面：仪表盘 / 用户 / 邀请码 / API Key / 积分流水 / 项目记录 / 站点设置
- 关闭窗口时可选是否停止服务
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import http.cookiejar

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    BASE = os.path.dirname(sys.executable)
else:
    BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8000
BASE_URL = "http://127.0.0.1:%d" % PORT
DATA_DIR = os.path.join(BASE, "data")
CONF_FILE = os.path.join(DATA_DIR, "desktop.json")
DEFAULT_ADMIN = {"username": "admin", "password": "admin123"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_cj = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cj))


def api(method, path, payload=None, timeout=15):
    """调用本地后端 API，自动携带 cookie。失败返回 {"error": ...}。"""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE_URL + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        with _opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            return {"error": "HTTP %d" % e.code}
    except Exception as e:
        return {"error": str(e)}


def load_conf():
    try:
        with open(CONF_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return dict(DEFAULT_ADMIN)


def save_conf(c):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(CONF_FILE, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def is_running():
    try:
        s = socket.create_connection(("127.0.0.1", PORT), timeout=1)
        s.close()
        return True
    except OSError:
        return False


_server_proc = None
_server_httpd = None
_srv_module = None


def start_server():
    """启动本地服务：exe 形态同进程后台线程运行；脚本形态拉起 server.py 子进程。"""
    global _server_proc, _server_httpd, _srv_module
    if is_running():
        return True
    if FROZEN:
        try:
            import server as _srv_module  # noqa: F811
            _srv_module.webbrowser.open = lambda u: None  # exe 内不再自动弹浏览器
            _server_httpd = _srv_module.start_server()
            return True
        except Exception:
            return False
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        w = exe[:-4] + "w.exe"
        if os.path.exists(w):
            exe = w
    env = dict(os.environ)
    env["N2D_NO_BROWSER"] = "1"
    try:
        _server_proc = subprocess.Popen(
            [exe, os.path.join(BASE, "server.py")],
            cwd=BASE, env=env, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return False
    for _ in range(40):
        if is_running():
            return True
        time.sleep(0.25)
    return False


def stop_server():
    global _server_proc, _server_httpd, _srv_module
    if FROZEN:
        try:
            if _srv_module is not None and _server_httpd is not None:
                _srv_module.stop_server(_server_httpd)
        except Exception:
            pass
        _server_httpd = None
        return
    if _server_proc and _server_proc.poll() is None:
        try:
            _server_proc.terminate()
        except Exception:
            pass
        return
    # 兜底：8000 端口若有占用且是我们拉起的服务，找不到进程则提示手动关闭
    messagebox.showinfo("提示", "服务进程未由本窗口管理，请手动关闭占用 8000 端口的进程。")


def restart_server():
    stop_server()
    time.sleep(0.6)
    return start_server()


def fmt_time(s):
    if not s:
        return "-"
    return str(s)[:19]


class DesktopApp:
    def __init__(self, root):
        self.root = root
        self.conf = load_conf()
        self.pages = {}
        self.status_var = tk.StringVar(value="正在启动…")
        self.login_ok = False

        root.title("Novel2Drama 后端管理端")
        root.geometry("1100x700")
        root.minsize(940, 580)
        try:
            try:
                icon_path = os.path.join(
                    getattr(sys, "_MEIPASS", BASE), "static", "favicon.png"
                )
                if os.path.exists(icon_path):
                    root.iconphoto(True, tk.PhotoImage(file=icon_path))
            except Exception:
                pass
        except Exception:
            pass

        self._build_toolbar()
        self._build_body()
        self._build_statusbar()

        self.after_job = None
        self.root.after(100, self._bootstrap)

    # ---------- UI 骨架 ----------
    def _build_toolbar(self):
        bar = ttk.Frame(self.root, padding=(10, 8))
        bar.pack(fill=tk.X)
        ttk.Label(bar, text="Novel2Drama", font=("Segoe UI", 13, "bold")).pack(side=tk.LEFT)
        self.light = tk.Label(bar, text="●", fg="#c0c0c0", font=("Segoe UI", 14))
        self.light.pack(side=tk.LEFT, padx=(18, 4))
        self.tool_status = ttk.Label(bar, text="检测中…", foreground="#666")
        self.tool_status.pack(side=tk.LEFT)
        ttk.Button(bar, text="打开后台", command=lambda: self._open_url("/admin")).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(bar, text="打开前台", command=lambda: self._open_url("/")).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(bar, text="重启服务", command=self._on_restart).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(bar, text="停止服务", command=self._on_stop).pack(side=tk.RIGHT, padx=(6, 0))

    def _build_body(self):
        body = ttk.Frame(self.root)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 4))
        nav = ttk.Frame(body, width=150)
        nav.pack(side=tk.LEFT, fill=tk.Y)
        nav.pack_propagate(False)
        content = ttk.Frame(body)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))

        items = [
            ("dashboard", "仪表盘"),
            ("users", "用户管理"),
            ("invites", "邀请码"),
            ("keys", "API Key"),
            ("logs", "积分流水"),
            ("history", "项目记录"),
            ("settings", "站点设置"),
        ]
        self.nav_btns = {}
        for key, label in items:
            b = tk.Button(nav, text=label, anchor="w", relief=tk.FLAT, bd=0,
                          padx=14, pady=9, bg="#f5f5f5", activebackground="#dbe9ff",
                          font=("Microsoft YaHei UI", 10), command=lambda k=key: self.show_page(k))
            b.pack(fill=tk.X, pady=1)
            self.nav_btns[key] = b
            page = self._make_page(key, content)
            self.pages[key] = page
        self.show_page("dashboard")

    def _make_page(self, key, parent):
        f = ttk.Frame(parent)
        f.grid(row=0, column=0, sticky="nsew")
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        if key == "dashboard":
            self._build_dashboard(f)
        elif key == "users":
            self._build_users(f)
        elif key == "invites":
            self._build_invites(f)
        elif key == "keys":
            self._build_keys(f)
        elif key == "logs":
            self._build_logs(f)
        elif key == "history":
            self._build_history(f)
        elif key == "settings":
            self._build_settings(f)
        return f

    def _build_statusbar(self):
        sb = ttk.Frame(self.root, padding=(10, 4))
        sb.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_var = tk.StringVar(value="准备就绪")
        ttk.Label(sb, textvariable=self.status_var, foreground="#888").pack(side=tk.LEFT)

    def show_page(self, key):
        for k, f in self.pages.items():
            f.grid_remove() if k != key else f.grid()
        for k, b in self.nav_btns.items():
            b.configure(bg="#cfe3ff" if k == key else "#f5f5f5")
        if key == "dashboard":
            self.refresh_dashboard()
        elif key == "users":
            self.refresh_users()
        elif key == "invites":
            self.refresh_invites()
        elif key == "keys":
            self.refresh_keys()
        elif key == "logs":
            self.refresh_logs()
        elif key == "history":
            self.refresh_history()
        elif key == "settings":
            self.refresh_settings()

    # ---------- 启动流程 ----------
    def _bootstrap(self):
        ok = start_server()
        if ok:
            self._set_running(True)
            if self._admin_login():
                self.refresh_dashboard()
                self.status_var.set("服务运行于 %s，管理会话已就绪" % BASE_URL)
                return
            messagebox.showwarning("登录失败", "管理员登录失败，请检查账号密码或稍后重试。")
        else:
            self._set_running(False)
            self.status_var.set("服务启动失败，请检查 8000 端口占用或 Python 环境")
            messagebox.showerror("启动失败", "无法启动后端服务，请确认 8000 端口未被占用后重试。")

    def _admin_login(self):
        uname = self.conf.get("username") or DEFAULT_ADMIN["username"]
        pwd = self.conf.get("password") or DEFAULT_ADMIN["password"]
        r = api("POST", "/api/auth/login", {"username": uname, "password": pwd})
        if r.get("ok") and r.get("user", {}).get("role") == "admin":
            self.login_ok = True
            self.admin_name = uname
            return True
        # 默认凭据失败时，让用户输入
        if uname == DEFAULT_ADMIN["username"] and pwd == DEFAULT_ADMIN["password"]:
            return False
        return False

    # ---------- 工具 ----------
    def _set_running(self, running):
        if running:
            self.light.configure(fg="#22b14c")
            self.tool_status.configure(text="服务运行中 · %s" % BASE_URL, foreground="#1a7f37")
        else:
            self.light.configure(fg="#e02020")
            self.tool_status.configure(text="服务已停止", foreground="#c0392b")

    def _open_url(self, path):
        webbrowser.open(BASE_URL + path)

    def _on_restart(self):
        self.status_var.set("正在重启服务…")
        self.root.update_idletasks()
        if restart_server():
            self._set_running(True)
            self.status_var.set("服务已重启，运行于 %s" % BASE_URL)
            self.refresh_dashboard()
        else:
            self._set_running(False)
            self.status_var.set("重启失败")

    def _on_stop(self):
        stop_server()
        time.sleep(0.4)
        if not is_running():
            self._set_running(False)
            self.status_var.set("服务已停止")
        else:
            self.status_var.set("服务仍在运行")

    def _on_close(self):
        if is_running():
            if messagebox.askyesno("退出", "后端服务正在运行，是否同时停止服务？\n\n选“是”=停止服务后退出；选“否”=保留服务仅退出管理端。"):
                stop_server()
        self.root.destroy()

    def _refresh_tree(self, tree, rows, cols):
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert("", tk.END, values=row)

    # ---------- 仪表盘 ----------
    def _build_dashboard(self, f):
        head = ttk.LabelFrame(f, text="服务概览", padding=12)
        head.pack(fill=tk.X, padx=10, pady=8)
        self.dash_labels = {}
        for i, (k, text) in enumerate([("users", "用户数"), ("credits", "总积分"), ("keys", "API Key"), ("hist", "项目记录")]):
            card = ttk.Frame(head)
            card.grid(row=0, column=i, padx=(0, 24))
            ttk.Label(card, text=text, foreground="#666").pack(anchor="w")
            lb = ttk.Label(card, text="-", font=("Segoe UI", 20, "bold"))
            lb.pack(anchor="w")
            self.dash_labels[k] = lb
        body = ttk.LabelFrame(f, text="最近积分流水", padding=8)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        cols = ("time", "user", "delta", "balance", "reason")
        self.dash_logs = ttk.Treeview(body, columns=cols, show="headings", height=10)
        for c, t, w in [("time", "时间", 150), ("user", "用户", 110), ("delta", "变动", 70), ("balance", "余额", 70), ("reason", "原因", 300)]:
            self.dash_logs.heading(c, text=t)
            self.dash_logs.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(body, orient="vertical", command=self.dash_logs.yview)
        self.dash_logs.configure(yscrollcommand=vs.set)
        self.dash_logs.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)

    def refresh_dashboard(self):
        users = api("GET", "/api/admin/users")
        keys = api("GET", "/api/admin/keys")
        logs = api("GET", "/api/admin/logs")
        hist = api("GET", "/api/history")
        us = users.get("users") or []
        self.dash_labels["users"].configure(text=str(len(us)))
        self.dash_labels["credits"].configure(text=str(sum(u.get("credits", 0) or 0 for u in us)))
        self.dash_labels["keys"].configure(text=str(len(keys.get("keys") or [])))
        self.dash_labels["hist"].configure(text=str(len(hist.get("items") or [])))
        rows = []
        for lg in (logs.get("logs") or [])[:12]:
            rows.append((fmt_time(lg.get("created_at")), lg.get("username", ""), lg.get("delta", 0), lg.get("balance", 0), lg.get("reason", "")))
        self._refresh_tree(self.dash_logs, rows, None)

    # ---------- 用户管理 ----------
    def _build_users(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill=tk.X, padx=10, pady=8)
        ttk.Button(bar, text="生成记录", command=self._user_records).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(bar, text="积分消耗", command=self._user_costs).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="加/改积分", command=self._user_set_credits).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="禁用", command=lambda: self._user_ban(True)).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="解禁", command=lambda: self._user_ban(False)).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="重置密码", command=self._user_password).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="删除用户", command=self._user_delete).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="刷新", command=self.refresh_users).pack(side=tk.RIGHT)
        wrap = ttk.Frame(f)
        wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        cols = ("id", "name", "role", "credits", "spent", "banned", "invited", "created")
        self.user_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("id", "ID", 50), ("name", "用户名", 130), ("role", "角色", 65), ("credits", "积分", 65), ("spent", "累计消耗", 75), ("banned", "封禁", 55), ("invited", "邀请人", 90), ("created", "注册时间", 140)]:
            self.user_tree.heading(c, text=t)
            self.user_tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.user_tree.yview)
        self.user_tree.configure(yscrollcommand=vs.set)
        self.user_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        self.user_rows = {}
        self.user_spent = {}
        self.all_logs = []

    def refresh_users(self):
        r = api("GET", "/api/admin/users")
        logs = api("GET", "/api/admin/logs")
        self.all_logs = logs.get("logs") or []
        # 按用户名聚合累计消耗（delta<0）
        spent_map = {}
        for lg in self.all_logs:
            un = lg.get("username") or ""
            d = lg.get("delta") or 0
            if d < 0:
                spent_map[un] = spent_map.get(un, 0) + abs(d)
        self.user_spent = spent_map
        rows = []
        self.user_rows = {}
        for u in (r.get("users") or []):
            uid = u.get("id")
            self.user_rows[uid] = u
            rows.append((uid, u.get("username"), u.get("role"), u.get("credits"),
                         spent_map.get(u.get("username"), 0),
                         "是" if u.get("banned") else "否", u.get("invited_by") or "-", fmt_time(u.get("created_at"))))
        self._refresh_tree(self.user_tree, rows, None)

    def _selected_user(self):
        sel = self.user_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一个用户")
            return None
        return self.user_tree.item(sel[0])["values"][0]

    def _selected_user_name(self):
        sel = self.user_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一个用户")
            return None
        return self.user_tree.item(sel[0])["values"][1]

    def _user_records(self):
        uid = self._selected_user()
        if uid is None:
            return
        uname = self._selected_user_name()
        r = api("GET", "/api/history")
        items = [it for it in (r.get("items") or []) if it.get("owner") == uname]
        dlg = tk.Toplevel(self.root)
        dlg.title("生成记录 - %s（共 %d 条）" % (uname, len(items)))
        dlg.geometry("860x460")
        dlg.transient(self.root)
        wrap = ttk.Frame(dlg, padding=8)
        wrap.pack(fill=tk.BOTH, expand=True)
        cols = ("id", "name", "chapters", "chars", "stage", "updated")
        tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("id", "ID", 55), ("name", "来源", 220), ("chapters", "章节", 60), ("chars", "字符", 80), ("stage", "阶段", 90), ("updated", "更新时间", 150)]:
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vs.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        for it in items:
            tree.insert("", tk.END, values=(it.get("id"), it.get("name"), it.get("chapter_count", "-"),
                                            it.get("char_count", "-"), it.get("stage", "-"),
                                            fmt_time(it.get("updated_at"))))
        ttk.Button(dlg, text="关闭", command=dlg.destroy).pack(pady=6)

    def _user_costs(self):
        uid = self._selected_user()
        if uid is None:
            return
        uname = self._selected_user_name()
        logs = [lg for lg in self.all_logs if lg.get("username") == uname]
        total_in = sum(lg.get("delta") or 0 for lg in logs if (lg.get("delta") or 0) > 0)
        total_out = sum(abs(lg.get("delta") or 0) for lg in logs if (lg.get("delta") or 0) < 0)
        dlg = tk.Toplevel(self.root)
        dlg.title("积分消耗 - %s（收入 %d · 消耗 %d）" % (uname, total_in, total_out))
        dlg.geometry("820x460")
        dlg.transient(self.root)
        wrap = ttk.Frame(dlg, padding=8)
        wrap.pack(fill=tk.BOTH, expand=True)
        cols = ("time", "delta", "balance", "reason")
        tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("time", "时间", 160), ("delta", "变动", 80), ("balance", "余额", 80), ("reason", "原因", 320)]:
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vs.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        for lg in logs:
            tree.insert("", tk.END, values=(fmt_time(lg.get("created_at")), lg.get("delta", 0),
                                            lg.get("balance", 0), lg.get("reason", "")))
        ttk.Button(dlg, text="关闭", command=dlg.destroy).pack(pady=6)

    def _user_set_credits(self):
        uid = self._selected_user()
        if uid is None:
            return
        v = simpledialog.askstring("调整积分", "输入新的积分余额（直接覆盖）：", parent=self.root)
        if v is None:
            return
        try:
            int(v)
        except ValueError:
            messagebox.showwarning("输入错误", "积分必须为整数")
            return
        r = api("POST", "/api/admin/users", {"action": "set_credits", "user_id": uid, "credits": int(v), "reason": "管理端调整"})
        if r.get("users") is not None:
            self.refresh_users()
            self.status_var.set("用户积分已更新")
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    def _user_ban(self, banned):
        uid = self._selected_user()
        if uid is None:
            return
        r = api("POST", "/api/admin/users", {"action": "ban" if banned else "unban", "user_id": uid})
        if r.get("users") is not None:
            self.refresh_users()
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    def _user_password(self):
        uid = self._selected_user()
        if uid is None:
            return
        pwd = simpledialog.askstring("重置密码", "输入新密码（至少 6 位）：", show="*", parent=self.root)
        if not pwd:
            return
        if len(pwd) < 6:
            messagebox.showwarning("输入错误", "密码至少 6 位")
            return
        r = api("POST", "/api/admin/users", {"action": "set_password", "user_id": uid, "password": pwd})
        if r.get("users") is not None:
            self.status_var.set("密码已重置")
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    def _user_delete(self):
        uid = self._selected_user()
        if uid is None:
            return
        name = self.user_rows.get(uid, {}).get("username", str(uid))
        if not messagebox.askyesno("确认删除", "将删除用户「%s」及其会话、积分流水和全部项目记录，且不可恢复。\n确定继续？" % name):
            return
        r = api("POST", "/api/admin/users", {"action": "delete", "user_id": uid})
        if r.get("users") is not None:
            self.refresh_users()
            self.status_var.set("用户已删除")
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    # ---------- 邀请码 ----------
    def _build_invites(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill=tk.X, padx=10, pady=8)
        ttk.Label(bar, text="生成数量：").pack(side=tk.LEFT)
        self.invite_cnt = ttk.Spinbox(bar, from_=1, to=100, width=5)
        self.invite_cnt.set(1)
        self.invite_cnt.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(bar, text="生成邀请码", command=self._invite_create).pack(side=tk.LEFT)
        ttk.Button(bar, text="刷新", command=self.refresh_invites).pack(side=tk.RIGHT)
        wrap = ttk.Frame(f)
        wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        cols = ("code", "used", "used_by", "created")
        self.invite_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("code", "邀请码", 240), ("used", "状态", 90), ("used_by", "使用者", 130), ("created", "创建时间", 150)]:
            self.invite_tree.heading(c, text=t)
            self.invite_tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.invite_tree.yview)
        self.invite_tree.configure(yscrollcommand=vs.set)
        self.invite_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)

    def refresh_invites(self):
        r = api("GET", "/api/admin/invites")
        rows = []
        for it in (r.get("invites") or []):
            rows.append((it.get("code"), "已使用" if it.get("used") else "未使用",
                         it.get("used_by") or "-", fmt_time(it.get("created_at"))))
        self._refresh_tree(self.invite_tree, rows, None)

    def _invite_create(self):
        try:
            n = int(self.invite_cnt.get() or 1)
        except ValueError:
            n = 1
        r = api("POST", "/api/admin/invites", {"action": "create", "count": n})
        if r.get("codes"):
            self.refresh_invites()
            self.status_var.set("已生成 %d 个邀请码" % len(r["codes"]))
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    # ---------- API Key ----------
    def _build_keys(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill=tk.X, padx=10, pady=8)
        ttk.Button(bar, text="添加 Key", command=self._key_add).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(bar, text="启用", command=lambda: self._key_enable(True)).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="停用", command=lambda: self._key_enable(False)).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="删除", command=self._key_delete).pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="刷新", command=self.refresh_keys).pack(side=tk.RIGHT)
        wrap = ttk.Frame(f)
        wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        cols = ("id", "name", "base_url", "model", "masked", "enabled")
        self.key_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("id", "ID", 45), ("name", "名称", 100), ("base_url", "API 地址", 240), ("model", "模型", 130), ("masked", "Key", 180), ("enabled", "启用", 60)]:
            self.key_tree.heading(c, text=t)
            self.key_tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.key_tree.yview)
        self.key_tree.configure(yscrollcommand=vs.set)
        self.key_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        self.key_rows = {}

    def refresh_keys(self):
        r = api("GET", "/api/admin/keys")
        rows = []
        self.key_rows = {}
        for k in (r.get("keys") or []):
            kid = k.get("id")
            self.key_rows[kid] = k
            rows.append((kid, k.get("name"), k.get("base_url"), k.get("model"),
                         k.get("api_key_masked") or "", "是" if k.get("enabled") else "否"))
        self._refresh_tree(self.key_tree, rows, None)

    def _selected_key(self):
        sel = self.key_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一个 Key")
            return None
        return self.key_tree.item(sel[0])["values"][0]

    def _key_add(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("添加 API Key")
        dlg.geometry("520x240")
        dlg.transient(self.root)
        dlg.grab_set()
        f = ttk.Frame(dlg, padding=14)
        f.pack(fill=tk.BOTH, expand=True)
        vars_ = {}
        for i, (k, label, defv) in enumerate([("name", "名称", "默认"), ("base_url", "API 地址", "https://api.deepseek.com/v1"), ("api_key", "Key", ""), ("model", "模型", "deepseek-chat")]):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", pady=3)
            v = tk.StringVar(value=defv)
            ttk.Entry(f, textvariable=v, width=52).grid(row=i, column=1, pady=3, sticky="ew")
            vars_[k] = v
        f.columnconfigure(1, weight=1)
        def submit():
            payload = {k: (v.get() or "").strip() for k, v in vars_.items()}
            if not all([payload["base_url"], payload["api_key"], payload["model"]]):
                messagebox.showwarning("提示", "地址 / Key / 模型不能为空", parent=dlg)
                return
            r = api("POST", "/api/admin/keys", {"action": "add", **payload})
            if r.get("keys") is not None:
                dlg.destroy()
                self.refresh_keys()
                self.status_var.set("API Key 已添加")
            else:
                messagebox.showerror("失败", r.get("error", "未知错误"), parent=dlg)
        btns = ttk.Frame(f)
        btns.grid(row=4, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(btns, text="保存", command=submit).pack(side=tk.LEFT, padx=6)
        ttk.Button(btns, text="取消", command=dlg.destroy).pack(side=tk.LEFT, padx=6)

    def _key_enable(self, enabled):
        kid = self._selected_key()
        if kid is None:
            return
        r = api("POST", "/api/admin/keys", {"action": "enable" if enabled else "disable", "key_id": kid})
        if r.get("keys") is not None:
            self.refresh_keys()
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    def _key_delete(self):
        kid = self._selected_key()
        if kid is None:
            return
        if not messagebox.askyesno("确认删除", "确定删除该 API Key？"):
            return
        r = api("POST", "/api/admin/keys", {"action": "delete", "key_id": kid})
        if r.get("keys") is not None:
            self.refresh_keys()
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))

    # ---------- 积分流水 ----------
    def _build_logs(self, f):
        wrap = ttk.Frame(f)
        wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)
        cols = ("time", "user", "delta", "balance", "reason")
        self.log_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("time", "时间", 160), ("user", "用户", 120), ("delta", "变动", 80), ("balance", "余额", 80), ("reason", "原因", 320)]:
            self.log_tree.heading(c, text=t)
            self.log_tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=vs.set)
        self.log_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)

    def refresh_logs(self):
        r = api("GET", "/api/admin/logs")
        rows = []
        for lg in (r.get("logs") or []):
            rows.append((fmt_time(lg.get("created_at")), lg.get("username", ""), lg.get("delta", 0), lg.get("balance", 0), lg.get("reason", "")))
        self._refresh_tree(self.log_tree, rows, None)

    # ---------- 项目记录 ----------
    def _build_history(self, f):
        wrap = ttk.Frame(f)
        wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)
        cols = ("id", "owner", "name", "chapters", "chars", "stage", "updated")
        self.hist_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for c, t, w in [("id", "ID", 50), ("owner", "用户", 100), ("name", "来源", 200), ("chapters", "章节", 60), ("chars", "字符", 80), ("stage", "阶段", 90), ("updated", "更新时间", 150)]:
            self.hist_tree.heading(c, text=t)
            self.hist_tree.column(c, width=w, anchor="w")
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.hist_tree.yview)
        self.hist_tree.configure(yscrollcommand=vs.set)
        self.hist_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        self.hist_tree.bind("<Double-1>", self._history_detail)

    def refresh_history(self):
        r = api("GET", "/api/history")
        rows = []
        self.hist_rows = {}
        for it in (r.get("items") or []):
            hid = it.get("id")
            self.hist_rows[hid] = it
            rows.append((hid, it.get("owner", ""), it.get("name", ""), it.get("chapter_count", "-"),
                         it.get("char_count", "-"), it.get("stage", "-"), fmt_time(it.get("updated_at"))))
        self._refresh_tree(self.hist_tree, rows, None)

    def _history_detail(self, _evt):
        sel = self.hist_tree.selection()
        if not sel:
            return
        hid = self.hist_tree.item(sel[0])["values"][0]
        it = self.hist_rows.get(hid)
        if not it:
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("项目详情 #%s - %s" % (hid, it.get("name", "")))
        dlg.geometry("620x460")
        dlg.transient(self.root)
        txt = tk.Text(dlg, wrap=tk.WORD, padx=10, pady=10)
        txt.pack(fill=tk.BOTH, expand=True)
        txt.insert(tk.END, json.dumps(it, ensure_ascii=False, indent=2))
        txt.configure(state=tk.DISABLED)
        ttk.Button(dlg, text="关闭", command=dlg.destroy).pack(pady=6)

    # ---------- 站点设置 ----------
    def _build_settings(self, f):
        body = ttk.LabelFrame(f, text="站点设置", padding=14)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)
        self.set_vars = {}
        defs = [
            ("enable_credits", "积分开关（开启后生成/评分扣积分）", "1 开 / 0 关"),
            ("register_open", "开放注册", "1 开 / 0 关"),
            ("invite_required", "注册需要邀请码", "1 需要 / 0 不需要"),
            ("register_credits", "注册赠送积分", "整数"),
            ("cost_stage1", "阶段1 每次消耗积分", "整数"),
            ("cost_stage2_per_ep", "阶段2 每集消耗积分", "整数"),
            ("cost_stage3", "阶段3 每次消耗积分", "整数"),
            ("cost_stage4", "阶段4 每次消耗积分", "整数"),
            ("cost_score", "评分每次消耗积分", "整数"),
        ]
        for i, (k, label, hint) in enumerate(defs):
            ttk.Label(body, text=label).grid(row=i, column=0, sticky="w", pady=4)
            v = tk.StringVar()
            ent = ttk.Entry(body, textvariable=v, width=10)
            ent.grid(row=i, column=1, sticky="w", padx=10)
            ttk.Label(body, text=hint, foreground="#999").grid(row=i, column=2, sticky="w")
            self.set_vars[k] = v
        btns = ttk.Frame(body)
        btns.grid(row=len(defs), column=0, columnspan=3, pady=(14, 0))
        ttk.Button(btns, text="保存设置", command=self._settings_save).pack(side=tk.LEFT, padx=6)
        ttk.Button(btns, text="刷新", command=self.refresh_settings).pack(side=tk.LEFT, padx=6)
        ttk.Label(body, text="提示：设置修改即时生效，无需重启服务。", foreground="#888").grid(
            row=len(defs) + 1, column=0, columnspan=3, sticky="w", pady=(10, 0))

    def refresh_settings(self):
        r = api("GET", "/api/admin/settings")
        st = r.get("settings") or {}
        for k, v in self.set_vars.items():
            v.set(str(st.get(k, "")))

    def _settings_save(self):
        payload = {}
        for k, v in self.set_vars.items():
            payload[k] = v.get().strip()
        r = api("POST", "/api/admin/settings", {"settings": payload})
        if r.get("settings") is not None:
            self.refresh_settings()
            self.status_var.set("站点设置已保存")
        else:
            messagebox.showerror("失败", r.get("error", "未知错误"))


def main():
    root = tk.Tk()
    app = DesktopApp(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
