# -*- coding: utf-8 -*-
"""小说文本解析、顺序识别与章节切分（零依赖标准库实现）"""

import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET

MAX_FILES = 10              # 单次上传文件数上限
CHUNK_CHARS = 8000          # 单次送 LLM 的文本上限
DOCX_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# 章节标题识别：第X章/回/节/卷/篇/集、序章、楔子、尾声、番外、Chapter N 等
CHAPTER_RE = re.compile(
    r"^\s*(?P<title>"
    r"第\s*[0-9零一二三四五六七八九十百千万]+\s*[章回节卷篇集部]"
    r"|序章|楔子|引子|尾声|终章|后记|番外"
    r"|Chapter\s*\d+|CHAPTER\s*\d+"
    r")[\s:：、.。]*",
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


def chunk_text(text, max_chars=CHUNK_CHARS):
    """超长文本自动切块：优先按章节，章节仍超长则按段落切分"""
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    chapters = detect_chapters(text)
    chunks = []
    lines = text.splitlines()
    for _, title, start, end in chapters:
        content = "\n".join(lines[start:end + 1]).strip()
        if not content:
            continue
        if len(content) <= max_chars:
            chunks.append(content)
            continue
        para_buf, para_len = [], 0
        for para in content.splitlines():
            if para_len + len(para) > max_chars and para_buf:
                chunks.append("\n".join(para_buf))
                para_buf, para_len = [], 0
            para_buf.append(para)
            para_len += len(para) + 1
        if para_buf:
            chunks.append("\n".join(para_buf))
    return chunks or [text]
