---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 3a1be40a6e81e14c9c5ff75ae80f2488_238bf2b49c3a11f19467525400287e28
    ReservedCode1: rCLj7yCFTRwFukWz885Hpfb6V3ma07giZ8o9V1ebek16N/WJEnSpyLflWoYQYcXZJN5Iot2dglMeqIlhzszBRCmrqT3EGt2Vl3PLDcQFyns8jnUH7GNs0GAQiP6znVFBx8f6Od6ASgwm7C4QbGLb2VcDI4Yq6ifdn1t8XoQXBZJx79BZMfgEPHx5roM=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 3a1be40a6e81e14c9c5ff75ae80f2488_238bf2b49c3a11f19467525400287e28
    ReservedCode2: rCLj7yCFTRwFukWz885Hpfb6V3ma07giZ8o9V1ebek16N/WJEnSpyLflWoYQYcXZJN5Iot2dglMeqIlhzszBRCmrqT3EGt2Vl3PLDcQFyns8jnUH7GNs0GAQiP6znVFBx8f6Od6ASgwm7C4QbGLb2VcDI4Yq6ifdn1t8XoQXBZJx79BZMfgEPHx5roM=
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
| 2026-08-19 | 内容库取舍 | 用户拍板：内容库没必要，移除；历史面板改为「继续创作（断点续跑）」 |
| 2026-08-19 | 续跑上下文方案 | 用户选 A：阶段2 补跑第 N 集时携带「最近已完成上一集的剧本结尾（3000 字）」作为前情提要，避免错开/回头重生成时前后不衔接 |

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

### 2026-08-17
- 多集标签页生成（用户需求：不同标签页实现每一集，生成时可选集数）：
  - 后端：`analyze.py` 新增 `split_episodes()`（按章节边界均分集数，章节不跨集，无章节按行均分）与 `parse_episode_select()`（解析 `1-5,3` 式集数选择表达式）；`sop.py` 新增 `STAGE_2_EPISODE_SCRIPT` 多集剧本模板（含集号/本集原文片段/上一集结尾钩子）；`server.py` 阶段2 支持 `episode_count`+`episode_select`，返回 `{episodes:[{no,content}], episode_count}`
  - 前端：阶段2/3/4 输出区顶部渲染「第N集」标签页（未生成集虚线标记），点击切换；阶段2 参数区可选总集数（默认10）与生成集数（留空=全部）；阶段3/4 依赖检查与生成均按当前集；编辑/评分/复制按当前集；导出按集分节；批量生成同步走多集
  - 兼容：旧单集字符串结果自动视为第1集；历史记录读写兼容数组
  - 验证：`split_episodes` 切10/3集正确、`parse_episode_select` 表达式正确、多集模板含集号/原文片段/上集钩子、单集回退正常；app.js 语法通过；GET / 与静态资源 200
- 效率并发改造（用户指令"改"，确认实施并发方案）：
  - 阶段2 多集：`ThreadPoolExecutor` 按 `concurrency`（默认3，前端1-8可配，越界收敛）并发生成各集；单集 `LLMError` 失败隔离，返回 `{no, content:'', error}` + 顶部 warning 提示可单独重试；集序按 no 稳定输出
  - 阶段1 超长文本：多块并发 2 路生成（`ThreadPoolExecutor(max_workers=2)`），失败块回退串行重试一次，输出 `### 分块 i/N` 合并
  - 前端：参数区新增并发数输入（id=concurrency，默认3）；单集/批量生成均透传 `concurrency`；失败集标签显示「（失败）」+title 错误提示，未生成集「（未生成）」
  - 验证：`temp/test_concurrency.py` mock LLM 全量通过——阶段2 10集并发 peak=3、第2/5集失败隔离且集序正确、concurrency 越界收敛；阶段1 2块并发 peak=2、失败块回退成功；server/app.js 语法通过；前后端字段一致
  - 未推送 GitHub
- UI 横向排版 + 分集折叠列表（用户需求：横向排版增大内容显示空间；分集处可收起方便找集数）：
  - 横向排版：`.sticky-bar` 改 flex 横向一行（步骤条 + 参数区 + 卡片头并排，压缩各块内边距/字号），`@media (max-width:1180px)` 回退纵向堆叠
  - 折叠列表：`#episodeTabs` 前新增 `#episodeBar`（「共 N 集」计数 + 全部展开/收起按钮）；多集正文改由折叠列表承载，默认展开当前集，点击标题展开/收起，失败/未生成集显示状态标记
  - 验证：browser-agent 实测 1280px 三块并排一行（垂直范围重叠、水平依次排列），1000px 纵向回退正常；折叠列表全部交互（共N集/默认展开/单集切换/全部展开收起/未生成与失败标记）通过；全程无 JS 报错
  - 未推送 GitHub

### 2026-08-19
- 断点续跑（用户核心需求：重开项目不重头来、结果保持稳定）：
  - 数据模型：历史记录 `history.json` 每条新增 `task` 字段（`stage1:{state}`、`stage2:{episodes:{no:done|failed}}`、stage3/4 同）；新增 `owner` 字段预留多账号归属
  - 后端：`HISTORY_LOCK` 读写锁；`_checkpoint_stage2()` 阶段2 并发生成每集完成即合并落盘（保留历史已完成集）；`/api/generate` 支持 `key`/`source_name`/`task` 元信息；`/api/library` 聚合接口（含 `task_summary`：各阶段状态 + 集数 done/total/failed）；history load 返回 task
  - 前端：`S.tasks` 状态 + `getPendingEpisodes/markEpisode/markStage/pendingSelectExpr` 工具；阶段2 生成前按断点计算只请求未完成集（全部完成直接跳过）；批量生成同逻辑；生成后逐集合并旧结果；`buildHistoryPayload` 携带 task、载入历史恢复 task、persistHistory 后实时刷新内容库
  - 验证：server/app.js 语法通过；`/api/library` 返回正确；save→library→load→delete 全链路 task 字段往返通过（临时测试数据已清理）；browser-agent 回归验证无 JS 报错
- 苹果风界面改造 + 内容库实时查询（用户需求：界面改苹果风；实时查询项目内容）：
  - 界面：`index.html` 全量重写——`#f5f5f7` 浅灰白底 + `#1d1d1f` 深色文字 + `#0071e3` 蓝色主按钮、毛玻璃顶栏（backdrop-filter）、大圆角卡片（14px）+ 柔和阴影、iOS 分段控件导航（工作台/内容库）、阶段胶囊步骤条、亮/暗双模式（prefers-color-scheme 自动跟随）
  - 内容库：新增 `/api/library` 后端聚合 + 前端内容库视图（搜索过滤、8s 轮询实时刷新、卡片网格：书名/章数/字数/四阶段+评分状态标签/进度条/剧本集数完成度/失败标记/owner 标签），点击卡片载入对应历史记录并跳回工作台；生成/编辑后自动刷新内容库
  - Bug 修复（browser-agent 回归发现）：`#libraryView` 切换需显式 `display:block`（CSS 默认 none 导致视图不可见）；`stageTagText` names 补 `score:"评分"` 键（避免 undefined 标签）
  - 验证：browser-agent 两次验证——首页苹果风元素正常渲染；内容库视图可见、卡片状态标签完整（拆解/剧本/分镜/提示词/评分）、搜索「浊骨」过滤正常、点击卡片载入历史正常、全程无 JS 报错
  - 未推送 GitHub
- 移除内容库：`server.py` 删 `library_items()` 与 `/api/library` 路由；`app.js` 删 `initLibrary`/`loadLibrary`/`renderLibraryCards` 与 persistHistory 内 loadLibrary 调用；`index.html` 删 nav-seg 分段控件、libraryView 视图块及 .lib-* / .nav-seg CSS；历史面板标题改「继续创作（断点续跑）」
  - 续跑前情提要：`server.py` 阶段2 从 `body.existing_episodes` 构建 `existing_map`，为每集取「小于自身的最大已生成集号」对应剧本，截取结尾 3000 字为 `prev_episode_block` 注入 payload；`sop.py` STAGE_2_EPISODE_SCRIPT 在全局拆解后新增 `{prev_episode_block}` 占位 + `build_prompt` 透传；前端 `btnGenerate` 阶段2 把已生成集（no+content）映射为 `existing_episodes` 随请求发送，实现补跑带上一集结尾做上下文
  - 断点标签：`app.js` 新增 `buildTaskTag()` 由 task 状态推导「▶ 接着做：生成剧本/分镜/提示词/评分」提示，`renderHistory` 展示
  - 验证：全量残留扫描（app.js/index.html/server.py 均无 library/内容库/nav-seg 字样）；PY/JS 语法通过；`/api/history/save` 200；首页 GET 200 且「继续创作（断点续跑）」渲染、无内容库入口；build_prompt 带/不带前情提要两种渲染正确；browser-agent 无头验证 5 项全过（页面无 JS 报错、顶栏无内容库、面板标题正确、历史条目正常渲染、《浊骨记》卷一v3改写.txt 显示「▶ 接着做：生成剧本」）
  - 未推送 GitHub
- 参数区横向排版 + 项目记录改名 + 记录删除（用户需求：红框参数放黑框横向；历史记录改「项目记录」；加删除选项）：
  - 横向排版：`index.html` 新增 `.tool-group` 带边框容器，步骤条与参数区同框横向并排；参数区 grid 三列（总集数/生成集数/并发数）横向，窄屏允许换行但仍保持三列；参数 label 缩短（说明移入 placeholder）；修复 `app.js` 中 `episodeParams` 内联样式 `display:block` 覆盖 CSS grid 导致参数纵向堆叠的缺陷（改 `display:grid`）
  - 项目记录：左侧面板标题「继续创作（断点续跑）」改为「项目记录」+ 副标题「点击载入继续创作 · 显示断点进度」；空态文案同步改为「暂无项目记录」
  - 删除选项：`app.js` `renderHistory` 每条记录右侧新增「删除」按钮（绝对定位、阻止冒泡），点击弹 confirm 确认后调 `/api/history/delete`（后端接口已存在）并刷新列表；若删除的是当前载入项目，同步清理 S.results/S.tasks/S.files 并重置工作台
  - 验证：JS 语法通过；browser-agent 两轮验证——首轮发现参数纵向堆叠缺陷（JS display:block 覆盖 grid），修复后复验通过：参数三列横向同排（y 坐标相同、x 递增 163px）、步骤条与参数区同处带边框 tool-group、项目记录标题与删除按钮正常、取消删除后记录仍在、全程无 JS 报错
  - 未推送 GitHub
- 删除按钮改二级菜单 + 分镜按集生成（用户反馈：删除与文字重合；分镜应选择哪一集一集一集生成，现只有第一集）：
  - 删除菜单：`renderHistory` 内联删除按钮移除，改右侧「⋯」按钮 + fixed 定位二级菜单（含「删除记录」红色项，点击后仍走 confirm + `/api/history/delete`）；菜单 fixed 定位脱离 overflow 容器不被裁切，点击条目外自动关闭
  - 分镜/提示词按集生成：`renderEpisodeTabs` 集数基准改为——阶段3/4 以**前一阶段**（阶段2/3）已生成集数列表渲染标签，未生成的分镜/提示词集显示「（未生成）」并提示「点击选中后点击上方生成按钮单独生成」；状态判断改用当前阶段结果（`curArr`）逐集匹配；点击某集切 `S.episode`，生成请求 context 取对应集、响应按 `S.episode` 写入该集，实现一集一集生成
  - 验证：node --check 语法通过；browser-agent 两轮——首轮：改动②全部通过（注入3集 stage2，分镜区正确显示共3集、未生成标记、点第2集 `S.episode=2`、请求 context 为第2集内容、仅选中集写入 stage3）；改动①功能通过但菜单被面板裁切，修复为 fixed 定位后复验：菜单不再被裁切、第二条完整显示，第一条菜单为标准浮层覆盖（背景不透明+阴影，点击外部关闭），无 JS 报错
  - 未推送 GitHub
- 顶部白块修复 + 默认集数=章数 + 推荐分集数量（用户反馈：测试按钮右侧"露出来"白块；要求默认集数等于章数、拆解分析时给出推荐分集数量）：
  - 白块根因：`#apiHint` 空 span 在 `.api-bar{flex;gap:8px}` 中宽0仍占 1 个 gap 位，叠加 header `padding-right:24px` 露出毛玻璃白底，视觉呈 32px 白色矩形块。修复：CSS 加 `#apiHint:empty{display:none}`，空提示不占位；测试按钮右缘仅剩正常 padding
  - 默认集数=章数：`app.js` 新增 `applyRecommendedEpisodes(chapters)`，解析文本/文件成功后回填 `episodeCount = min(章数, 99)`（默认每章1集）
  - 推荐分集数量：同函数计算 `推荐 = clamp(ceil(章数/4), 1, 99)`（每集约4章），显示在参数区「总集数」label 旁（`#epRec`「推荐X集」）+ input title 说明
  - 未生成也有标签：保持上轮实现（阶段3/4 以阶段2/3 集数为基准渲染，未生成集显示「（未生成）」），实测注入3集 stage2 后阶段3 正确渲染 3 个未生成标签
  - 验证：node --check 通过；browser-agent 实测——白块消失（apiHint 空 display:none、不占 gap、仅剩24px 正常 padding）；4章样本文本解析后总集数=4、label 旁显示「推荐1集」、title 说明正确；未生成多集标签行为正常；全程无 JS 报错
  - 未推送 GitHub

---

## 四、未解决问题（优先级最高）

- （2026-08-17 已解决：阶段1 并发 2 路已实施并通过验证）
*（内容由AI生成，仅供参考）*
*（内容由AI生成，仅供参考）*
*（内容由AI生成，仅供参考）*


## 2026-08-20 前后台管理系统改造（G:\FJ 新工程）

- 数据层从 history.json 迁移至 SQLite（data/novel2drama.db），零第三方依赖
- 新增注册/登录/登出/改密（PBKDF2 密码哈希 + Cookie Session），默认管理员 admin/admin123（请尽快修改）
- 邀请码注册（后台生成），注册赠送积分，生成/评分按站点设置扣积分（阶段2按集扣费）
- 历史记录按用户隔离（owner 字段）；删除用户级联清理会话/流水/记录
- 后台管理页 /admin：用户管理（调积分/封禁/重置密码/删除）、邀请码、积分流水、API Key（服务端默认 Key）、站点设置
- 未登录可浏览首页，生成与历史需登录；越权访问 admin 返回 403
- 已知待办：生成接口积分扣费已接入（阶段1/2/3/4/评分），测试 Key 未填时回退服务端默认 Key；上线部署（Cloudflare Tunnel）待做
*（内容由AI生成，仅供参考）*
