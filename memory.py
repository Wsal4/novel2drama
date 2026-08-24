# -*- coding: utf-8 -*-
"""剧集结构化记忆（借鉴 awesome-novel-agent 的动态记忆机制）

每集剧本生成完成后，由 LLM 提取该集的结构化记忆（角色状态 / 剧情推进 /
钩子台账 / 文风偏好），按集快照写入 data/memory/{source}/ep-{N}.md。
生成后续集数时，把前面所有集的记忆合并为 memory_block 注入提示词，
替代原先只携带"上一集结尾 3000 字"的弱上下文。

按集快照天然支持：
- 断点续跑：任何时刻重进项目，都从已有快照恢复记忆
- 按集重跑：重跑第 N 集时覆盖 ep-N.md，不影响其它集
- 记忆兜底：合并注入时按最近优先截断，防止上下文无限膨胀
"""

import os
import sys

# 与 server.py / db.py 保持一致：frozen 时数据写 exe 同目录 data\
if getattr(sys, "frozen", False):
    _BASE = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    _BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(_BASE, "data")
MEMORY_ROOT = os.path.join(DATA_DIR, "memory")

# 注入单集时合并记忆的总上限（超出后保留最近的记忆，旧记忆自动被压缩掉）
LOAD_MAX_CHARS = 6000
# 单集记忆目标长度（LLM 提取时约束）
EXTRACT_MAX_CHARS = 600


def _safe(source):
    """把记录名转成安全目录名，避免路径穿越/非法字符"""
    out = "".join(c for c in (source or "unnamed") if c.isalnum() or c in "-_.")
    return out or "unnamed"


def memory_dir(source):
    d = os.path.join(MEMORY_ROOT, _safe(source))
    os.makedirs(d, exist_ok=True)
    return d


def episode_path(source, ep_no):
    return os.path.join(memory_dir(source), "ep-%03d.md" % int(ep_no))


def episode_exists(source, ep_no):
    return os.path.exists(episode_path(source, ep_no))


def list_episodes(source):
    """返回已存在记忆的集号列表（升序）"""
    d = memory_dir(source)
    out = []
    if not os.path.isdir(d):
        return out
    for name in os.listdir(d):
        if name.startswith("ep-") and name.endswith(".md"):
            try:
                out.append(int(name[3:-3]))
            except ValueError:
                continue
    return sorted(out)


def load_memory_block(source, up_to_ep, max_chars=LOAD_MAX_CHARS):
    """读取 ep-1..ep-(up_to_ep-1) 的记忆，合并为注入块；超长时保留最近几集。

    返回空串表示没有可用记忆。
    """
    files = []
    for n in range(1, int(up_to_ep)):
        p = episode_path(source, n)
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    txt = f.read().strip()
                if txt:
                    files.append((n, txt))
            except OSError:
                continue
    if not files:
        return ""
    parts = []
    total = 0
    for n, txt in reversed(files):
        if parts and total + len(txt) > max_chars:
            break
        parts.append("#### 第 %d 集记忆\n%s" % (n, txt))
        total += len(txt)
    parts.reverse()
    return "\n\n".join(parts)


def save_episode_memory(source, ep_no, content):
    """原子写入单集记忆快照（先写临时文件再 replace，避免半截文件）"""
    p = episode_path(source, ep_no)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, p)


def clear_episode_memory(source, ep_no):
    """删除单集记忆快照（重跑该集时由调用方决定是否清理）"""
    p = episode_path(source, ep_no)
    if os.path.exists(p):
        try:
            os.remove(p)
        except OSError:
            pass


def extract_episode_memory(call, source, ep_no, script_content):
    """调用 LLM 提取本集记忆并落盘。

    失败仅返回 False，不抛异常（记忆是增强项，不能阻塞剧本生成主流程）。
    """
    try:
        from sop import build_memory_prompt
        prompt = build_memory_prompt({"episode_no": ep_no, "script": script_content})
        content = call(prompt).strip()
        if not content:
            return False
        if len(content) > EXTRACT_MAX_CHARS * 3:  # 极端异常输出兜底
            content = content[: EXTRACT_MAX_CHARS * 3]
        save_episode_memory(source, ep_no, content)
        return True
    except Exception:
        return False
