# -*- coding: utf-8 -*-
"""小说文本解析、顺序识别与章节切分（零依赖标准库实现）"""

import io
import os
import re
import math
import zipfile
import xml.etree.ElementTree as ET

MAX_FILES = 10              # 单次上传文件数上限
CHUNK_CHARS = 30000         # 单次送 LLM 的文本上限（合并相邻章节成大块，减少调用次数）
DOCX_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# 章节标题识别：第X章/回/节/卷/篇/集、序章、楔子、尾声、番外、Chapter N 等。
# 标题后只允许跟分隔符（空格/冒号/顿号/中点/连字符/下划线）再接标题文本；
# 若紧跟逗号、句号、感叹号、问号等正文标点，视为正文句子而非章节标题。
CHAPTER_RE = re.compile(
    r"^\s*(?P<title>"
    r"第\s*[0-9零一二三四五六七八九十百千万]+\s*[章回节卷篇集部]"
    r"|序章|楔子|引子|尾声|终章|后记|番外"
    r"|Chapter\s*\d+|CHAPTER\s*\d+"
    r")(?P<rest>[\s:：、·\-—_][^，。！？!?]*)?\s*$",
    re.IGNORECASE,
)


def natural_key(name):
    """自然排序键：文件名中的数字按数值参与排序（1 < 2 < 10）"""
    parts = re.split(r"(\d+)", name)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def decode_bytes(data):
    """自动识别编码（UTF-8 优先，兼容 GBK 中文文本）"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, ValueError):
            continue
    return data.decode("utf-8", errors="replace")


def parse_file(name, data):
    """按扩展名解析文件为纯文本，支持 txt / md / docx"""
    ext = os.path.splitext(name)[1].lower()
    if ext == ".docx":
        return parse_docx(data)
    return decode_bytes(data)


def parse_docx(data):
    """零依赖解析 docx：解压 document.xml 提取段落文本"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml_data = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError("docx 解析失败: %s" % e) from e
    root = ET.fromstring(xml_data)
    paras = []
    for p in root.iter(DOCX_NS + "p"):
        text = "".join(t.text or "" for t in p.iter(DOCX_NS + "t"))
        if text.strip():
            paras.append(text)
    return "\n".join(paras)


def detect_chapters(text):
    """识别章节结构，返回 [(序号, 标题, 起始行, 结束行)]；无法识别时返回 [(0,'全文',0,末行)]"""
    lines = text.splitlines()
    matches = []
    for i, line in enumerate(lines):
        m = CHAPTER_RE.match(line)
        if m and len(line.strip()) <= 40:
            matches.append((i, line.strip()))
    if not matches:
        return [(0, "全文", 0, len(lines) - 1)]
    chapters = []
    for idx, (start, title) in enumerate(matches):
        end = matches[idx + 1][0] - 1 if idx + 1 < len(matches) else len(lines) - 1
        chapters.append((idx + 1, title, start, end))
    return chapters


def count_text(text):
    """字数统计（用户口径）：章节标题行不计入、换行空格不计入。
    返回 (char_count, hanzi_count)：char_count 为去空白后的字符总数，hanzi_count 为纯汉字数。"""
    hanzi_re = re.compile(r"[\u4e00-\u9fff]")
    char_count = 0
    hanzi_count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) <= 40 and CHAPTER_RE.match(stripped):
            continue
        compact = re.sub(r"\s+", "", line)
        char_count += len(compact)
        hanzi_count += len(hanzi_re.findall(compact))
    return char_count, hanzi_count


def chunk_text(text, max_chars=CHUNK_CHARS):
    """超长文本自动切块：优先按章节贪心合并（相邻小章合并成大块，减少 LLM 调用次数），
    单章仍超长则按段落切分；文本不长于 max_chars 时整体返回。"""
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    chapters = detect_chapters(text)
    lines = text.splitlines()
    chunks = []
    # 无法识别章节时按段落切分
    if len(chapters) == 1 and chapters[0][1] == "全文":
        return _split_paragraphs(text, max_chars) or [text]

    buf, buf_len = [], 0
    def flush():
        nonlocal buf, buf_len
        if buf:
            chunks.append("\n".join(buf))
            buf, buf_len = [], 0
    for _, title, start, end in chapters:
        content = "\n".join(lines[start:end + 1]).strip()
        if not content:
            continue
        if len(content) <= max_chars:
            if buf_len + len(content) + 1 <= max_chars:
                buf.append(content)
                buf_len += len(content) + 1
            else:
                flush()
                buf.append(content)
                buf_len = len(content) + 1
        else:
            flush()
            chunks.extend(_split_paragraphs(content, max_chars))
    flush()
    return chunks or [text]


def _split_paragraphs(content, max_chars):
    """按段落切分超长内容（单章/整文超长时使用）"""
    chunks = []
    para_buf, para_len = [], 0
    for para in content.splitlines():
        if para_len + len(para) > max_chars and para_buf:
            chunks.append("\n".join(para_buf))
            para_buf, para_len = [], 0
        para_buf.append(para)
        para_len += len(para) + 1
    if para_buf:
        chunks.append("\n".join(para_buf))
    return chunks


def split_episodes(text, episode_count=10):
    """将小说按章节边界均分为指定集数（章节不跨集）。

    返回 [(ep_no, title, start_line, end_line), ...]；
    无法识别章节时按行均分；集数超过可切分上限时自动截断。
    """
    text = text.strip()
    if episode_count < 1:
        episode_count = 1
    lines = text.splitlines()
    if not lines:
        return []
    chapters = detect_chapters(text)
    if len(chapters) == 1 and chapters[0][1] == "全文":
        # 无章节：按行均分
        total = len(lines)
        size = max(1, math.ceil(total / episode_count))
        eps = []
        for i in range(episode_count):
            s = i * size
            e = min(total, (i + 1) * size)
            if s >= e:
                break
            eps.append((i + 1, "第%d集" % (i + 1), s, e - 1))
        return eps
    # 按章节边界均分：每集章数 = ceil(总章数 / 集数)
    n_chap = len(chapters)
    per = math.ceil(n_chap / episode_count)
    eps = []
    for i in range(episode_count):
        cs = i * per
        ce = min(n_chap, (i + 1) * per)
        if cs >= ce:
            break
        start = chapters[cs][2]
        end = chapters[ce - 1][3]
        eps.append((i + 1, "第%d集" % (i + 1), start, end))
    return eps


def parse_episode_select(s, total):
    """解析前端集数选择表达式，如 '1-5'、'1,3,5'、'2'；留空/非法返回全部。"""
    s = (s or "").strip()
    if not s:
        return list(range(1, total + 1))
    sel = set()
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, _, b = part.partition("-")
            try:
                a, b = int(a), int(b)
                if a > b:
                    a, b = b, a
                sel.update(range(max(1, a), min(total, b) + 1))
            except ValueError:
                continue
        else:
            try:
                n = int(part)
            except ValueError:
                continue
            if 1 <= n <= total:
                sel.add(n)
    return sorted(sel) if sel else list(range(1, total + 1))
