---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 3a1be40a6e81e14c9c5ff75ae80f2488_905eb445997711f19467525400287e28
    ReservedCode1: +h/64N6pDQ8Jw/178xAARfLCOJV5QN29lqMD9JGvQhmT5dPCS+QDF+4Zo1cCuDCunY5gCekCuGpbZGGYluaJm3b5AYm6Zymesv++ygkytA9aGZ+VrxV0gm31ivlK24W7t16ndZe7pzCpQDFOZyGORTu6dMpbci6SL8H0YpFYSfxbyLPKSAupCKPYMjM=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 3a1be40a6e81e14c9c5ff75ae80f2488_905eb445997711f19467525400287e28
    ReservedCode2: +h/64N6pDQ8Jw/178xAARfLCOJV5QN29lqMD9JGvQhmT5dPCS+QDF+4Zo1cCuDCunY5gCekCuGpbZGGYluaJm3b5AYm6Zymesv++ygkytA9aGZ+VrxV0gm31ivlK24W7t16ndZe7pzCpQDFOZyGORTu6dMpbci6SL8H0YpFYSfxbyLPKSAupCKPYMjM=
---



# Novel2Drama 项目记录

> 本文件是项目的问题追踪、决策记录与修复日志，持续维护。
> 新增问题时按「问题追踪」模板登记；修复完成后更新状态。

- 仓库：https://github.com/Wsal4/novel2drama
- 本地目录：output\novel2drama
- 启动：`python server.py` → http://127.0.0.1:8000

---

## 一、问题追踪

| # | 问题 | 根因 | 状态 | 修复方案 / 说明 |
|---|------|------|------|-----------------|
| 1 | 字数统计虚高（60章显示30万字，实际24万） | `server.py` 用 `len(text)` 统计全部字符，含标题/换行/空格/标点；用户文件疑有目录/版权页杂质 | ✅ 已修复 | `analyze.py` 新增 `count_text()`：章节标题行不计入、换行空格不计入；返回 `(char_count, hanzi_count)`；前端显示「X章 · X.X万字符（汉字X.X万）」 |
| 2 | 阶段1生成太慢（60章→60块→60次串行调用，20~60分钟） | `chunk_text` 每章≤8000字符单独成块；且60块累计5~9万字，阶段2只取前12000字符，大半无用 | ✅ 已修复 | `CHUNK_CHARS` 8000→30000；`chunk_text` 改为章节贪心合并（相邻小章合并成大块，超长单章按段落切分）；阶段1提示词增加「多章节整体提炼」引导；预估 24万字 阶段1 从 20~60分 → 1~4分 |
| 3 | 阶段2生成报错 `KeyError: '场景名'` | `sop.py` STAGE_2_SCRIPT 含 `### 场景1：{场景名}`，`.format()` 渲染时被当字段名 | ✅ 已修复 | `{场景名}` → `{{场景名}}` 转义；此前未暴露因阶段1太慢从未跑到阶段2 |
| 4 | 生成结果刷新即丢 | 前端仅内存保存 `S.results`，无持久化 | ✅ 已修复 | 后端新增 `data/history.json` 持久化 + 4 个 API（list/save/load/delete）；前端左侧「历史记录」面板：自动保存、刷新、点击载入、阶段进度标签；编辑后同步保存；从历史载入的来源禁止重生成阶段1（防覆盖） |
| 5 | 操作按钮随滚动消失 | 顶部工具栏（步骤条+文件信息+按钮）未固定 | ✅ 已修复 | `index.html` 将 steps + card-head 包入 `.sticky-bar`（`position:sticky; top:0; z-index:20`），滚动时始终钉在顶部 |
| 6 | 章节数显示 61 章（期望 60） | 正文段落「第四卷，他翻开封皮，手停住了。」（行1184）以「第X卷」开头且行短（≤40），被 `CHAPTER_RE` 前缀匹配误判为卷标题 | ✅ 已修复 | 收紧正则：标题后只允许跟分隔符（空格/冒号/顿号/中点/连字符/下划线）再接标题文本，紧跟逗号/句号/感叹号/问号等正文标点即判为正文；`detect_chapters` 复测 61→60，误判行不再命中，边界用例通过 |
| 7 | 阶段1→2 上下文超 12000 字截断丢尾部 | `MAX_CONTEXT=12000` 截断 | ⏳ 待办（可选） | 上下文压缩器方案未实现 |
| 8 | 公网部署不完善 | 无鉴权、无进程守护 | ⏳ 待办（可选） | 需改造：去默认Key兜底、加访问鉴权、systemd + Caddyfile |

---

## 二、决策记录

| 日期 | 决策 | 内容 |
|------|------|------|
| 2026-08-16 | 字数统计口径 | 章节标题行不计算；换行空格不计算（用户拍板） |
| 2026-08-16 | 分块策略 | `CHUNK_CHARS=30000`，相邻章节贪心合并成大块，减少 LLM 调用次数 |
| 2026-08-16 | 并发策略（方案） | 阶段1 分块调用并发 2 路（ThreadPoolExecutor，失败回退串行）——已定方案，未在本次改动中实施，需确认 |
| 2026-08-16 | 历史记录 | 生成/评分/编辑后自动持久化到 `data/history.json`；清空当前会话不影响历史 |
| 2026-08-16 | 历史载入保护 | 从历史载入的来源标记 `fromHistory`，禁止重新生成阶段1（防止覆盖拆解结果） |

---

## 三、修复日志

### 2026-08-16
- 字数统计：`count_text()` 新口径 + `hanzi_count` 字段 + 前端新格式展示（问题1）
- 分块效率：贪心合并 + 30000 上限（问题2）
- 阶段2：`{场景名}` 转义（问题3）
- 历史记录：后端 4 API + 前端面板 + 自动保存（问题4）
- 固定操作区：`.sticky-bar` 置顶（问题5）
- 验证：Python/JS 语法通过；count_text 口径测试通过；60章小样本贪心合并生效；历史 save/load/delete 端到端通过；无头 Chrome 截图确认 UI 正常
- 章节数修复：`CHAPTER_RE` 收紧为「标题后仅跟分隔符，正文标点即判正文」；`《浊骨记》全文.txt` 复测 61→60 章（问题6）

---

## 四、未解决问题（优先级最高）

- [ ] #2 附注 阶段1 并发 2 路方案是否实施（已定方案未实施）
*（内容由AI生成，仅供参考）*
*（内容由AI生成，仅供参考）*
