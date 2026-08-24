# -*- coding: utf-8 -*-
"""四阶段 SOP 提示词模板：拆解 -> 剧本 -> 分镜 -> 提示词
v2 融合 WGB 设计：导演指令卡全局锚点 + 分集大纲前置规划 + 角色资产卡一致性锚点
"""

# ---------- 阶段0：导演指令卡（全局风格锚点，注入所有阶段） ----------
STAGE_0_DIRECTOR = """你是影视开发总监，正在为一部小说改编短剧做全局导演设定。请基于以下小说信息与用户偏好，输出一份《导演指令卡》，作为整部短剧的全局风格锚点。后续所有阶段（拆解/大纲/剧本/分镜/提示词）都必须严格遵守本指令卡。

输出 Markdown，严格包含以下四节：

## 1. 风格定位
- 视觉风格：整体画面质感，3-5 个关键词（如：电影级写实 / 国风水墨 / 赛博朋克 / 暖色治愈 / 暗黑悬疑）
- 叙事节奏：快节奏强冲突 / 慢热细腻 / 悬疑层层递进 等
- 台词风格：短句口语 / 古风典雅 / 冷幽默 等
- 配乐氛围：适合的情绪基调

## 2. 改编铁律
（固定五条，原样输出）
1. 保留原作核心主题
2. 保持人物性格一致
3. 不随意增加不存在的人物
4. 不改变核心剧情逻辑
5. 优先考虑影视可拍摄性

## 3. 全局指令
用 5-8 条简洁命令式语句，约束所有阶段的产出。示例方向：
- 每集必须黄金 3 秒开场
- 人物视觉特征全剧一致，禁止中途变形
- 心理描写一律转为动作 + 画外音
- 每集结尾必须埋钩子

## 4. 视觉锚点
给出全剧统一的画面基调描述：色调 / 光线 / 构图偏好 / 场景氛围，供生图与视频生成保持全剧一致。

小说信息：
名称：{novel_name}
简介/用户偏好：{user_notes}"""


# ---------- 阶段1：长文分块局部拆解（同一框架，只提炼本片段） ----------
STAGE_1_DECOMPOSE = """你是资深短剧策划，擅长把小说改编为短视频剧本。以下小说内容可能只是全书的一部分（由多个章节合并而成），你与其它分块共用同一套拆解框架，请只提炼本片段内出现的要素，供最终全局合并使用，不要编造片段外的内容。请对以下小说内容进行拆解分析，严格按四要素输出：

## 1. 核心人物（本片段出现）
列出主要人物：姓名 / 视觉特征（外貌、服饰，便于后续生图保持一致） / 性格 / 动机 / 人物关系

## 2. 核心场景（本片段出现）
故事发生的环境、时代背景、关键场景清单

## 3. 核心冲突（本片段出现）
列出可视觉化的冲突点（优先动作、对话、事件冲突），标注冲突强度（高/中/低）

## 4. 情绪曲线（本片段局部）
用箭头描述本片段情绪走向（如：平淡 → 张力上升 → 爆发 → 悬念）

硬性要求：
- 若内容包含多个章节，优先提炼本片段内贯穿的核心人物/场景/冲突，避免逐章罗列流水账
- 删除无关支线、心理描写、背景说明
- 只保留能转化为画面的内容
- 输出为 Markdown 分节，结构与四要素一致，供全局合并

小说内容：
{novel_text}"""


# ---------- 阶段1合并：全局四要素 + 影视圣经 + 角色资产卡（全局设定包） ----------
STAGE_1_MERGE = """你是资深短剧策划。以下是同一部小说按文本顺序分块拆解出的多份要素片段（人物/场景/冲突/情绪），各块共用同一套四要素框架、内容互不重复但可能有视角差异。请按同一框架将各块聚合为一份全局统一的拆解分析，并输出《影视圣经核心设定》与《角色资产卡》，共同构成全局设定包。

第一部分 · 全局四要素（严格按框架只输出一份完整内容，禁止分块罗列）：
- 核心人物：同一人物只保留一次，视觉特征合并去重并保证全篇一致，人物关系按全文梳理
- 核心场景：跨块场景合并去重，按全篇脉络列出关键场景清单
- 核心冲突：按全篇发生顺序排序，标注冲突强度（高/中/低），删除重复项
- 情绪曲线：将各块的局部曲线串联为一条贯穿全篇的整体曲线

第二部分 · 推荐分集：
全书共 {chapter_count} 章，按每集约 4 章计算，必须用「推荐 N 集」的固定格式给出推荐集数与一句理由（例如：推荐 15 集，理由……）

第三部分 · 影视圣经核心设定：
- 世界观规则：本剧世界运行的基本规则，3-5 条
- 时代背景：时间 / 地点 / 整体氛围
- 重要时间线：贯穿全剧的关键事件顺序（按时间排列，可 5-10 条）
- 核心视觉资产：标志性场景 / 道具 / 元素，每项含可直接用于生图的一致性描述

第四部分 · 角色资产卡：
每个主要角色输出一张卡片，格式：
### 角色名
- 身份/年龄
- 外貌锚点：发型/脸型/体型/服装/标志性元素（可直接用于 AI 生图的一致性描述，必须具体到颜色、材质、形态，禁止"英俊/美丽"等模糊词）
- 语言风格
- 标志性动作/表情
- 外貌变化：分阶段标注（如少年期→成年期，无则写"无"）
- 一致性ID：C01、C02…（按出场顺序编号，全剧唯一）

总硬性要求：
- 只保留能转化为画面的全局有效内容，删除各块间的重复罗列与流水账
- 资产卡描述必须具体到可被 AI 视频模型稳定复现
- 资产卡与人物/场景要素完全一致，不得引入新设定
- 输出为 Markdown 分节，四个部分依次输出

各分块拆解结果：
{chunk_results}"""


# ---------- 阶段1.5：分集大纲规划（阶段2前置，先规划再写） ----------
STAGE_1_PLAN = """你是短剧总编剧。基于以下《全局设定包》与全书章节数，制定分集大纲，供逐集剧本编写使用。

总集数：{episode_count} 集
全书章节：{chapter_count} 章（默认每集约 4 章，可微调以匹配剧情节奏）

输出 Markdown，每集一节，严格按此格式：
### 第N集
- 标题：（10 字以内）
- 对应章节：第 X-Y 章
- 核心事件：本集要讲清楚的主线事件（1-2 条，具体可执行）
- 本集钩子：结尾悬念/看点（必须能勾引下一集）
- 改编要点：压缩/扩展/合并/新增过渡的处理说明

硬性要求：
- 严格按文本顺序推进剧情，不得跳跃、不得提前泄露后续情节
- 每集必须有独立的高潮或转折，避免流水账
- 钩子层层递进：前集钩子在本集或下集兑现，新钩子持续埋设
- 集数与章节匹配：每集约 4 章内容（节奏快可 2-3 章，慢可 5-6 章）
- 严格遵循全局设定包中的人物关系与世界观规则

全局设定包：
{setting_pack}"""


# ---------- 阶段2：单集剧本 ----------
STAGE_2_SCRIPT = """你是爆款短剧编剧。基于以下拆解结果，将小说改编为短剧剧本（第1集，单集时长约{tik_duration}分钟）。

硬性要求：
- 黄金3秒钩子开场（第一句台词或第一个动作必须抓人）
- 每30秒一个新信息点或冲突升级
- 结尾留悬念（勾引下一集）
- 心理描写一律改为动作 + 画外音（VO）
- 台词每句不超过15字，口语化
- 场景变化不超过{scene_limit}个

输出格式（Markdown）：
## 第1集 {episode_title}
### 场景1：{{场景名}}
【地点】【时间】【人物】
动作描述
角色：台词
（画外音）xxx

拆解结果：
{decompose_result}"""


STAGE_2_EPISODE_SCRIPT = """你是爆款短剧编剧。基于小说全局设定包、本集大纲与「第{episode_no}集」对应的小说原文，将小说改编为短剧剧本（第{episode_no}集，单集时长约{tik_duration}分钟）。

硬性要求：
- 本集剧情严格遵循下方「本集大纲」的核心事件与钩子安排，素材取自下方「本集小说原文」；大纲与原文冲突时以大纲的剧情目标为准，用原文素材实现
- 不得提前泄露后续情节{prev_end_hint}
- 严格衔接下方「项目记忆」中的角色状态与已发生剧情，不得与之矛盾；人物行为、情绪、关系必须连续
- 本集新埋的钩子须与前文未兑现钩子方向一致或自然承接
- 黄金3秒钩子开场（第一句台词或第一个动作必须抓人）
- 每30秒一个新信息点或冲突升级
- 结尾留悬念（勾引下一集）
- 心理描写一律改为动作 + 画外音（VO）
- 台词每句不超过15字，口语化
- 场景变化不超过{scene_limit}个

输出格式（Markdown）：
## 第{episode_no}集 {episode_title}
### 场景1：{{场景名}}
【地点】【时间】【人物】
动作描述
角色：台词
（画外音）xxx

导演指令（全局风格锚点，必须遵守）：
{director_block}
本集大纲：
{episode_plan}
全局设定包（人物/场景/冲突/情绪/圣经/资产卡，用于人设一致）：
{decompose_result}
{prev_episode_block}
{memory_block}
本集小说原文：
{novel_segment}"""


# ---------- 阶段2 记忆提取 ----------
STAGE_2_MEMORY_EXTRACT = """你是短剧项目档案员。基于以下第{episode_no}集剧本，提取本集结构化记忆，供后续集数保持全剧连续性。仅输出以下四节 Markdown，不要复述剧本原文，总字数不超过 {max_chars} 字：

## 角色状态
列出本集出场角色：角色名 | 当前状态/情绪 | 与主角关系变化 | 最新目标（每角色一行）

## 剧情推进
本集发生的 1-3 条关键剧情事件，每条一行，含集号

## 钩子台账
- 新埋：本集新埋的悬念/钩子（含集号）
- 已兑现：本集兑现了哪些前文钩子（含集号）

## 文风与偏好
本集体现的叙事风格要点（节奏、台词口吻、转场手法等），2-3 条，供后续集保持一致

第{episode_no}集剧本：
{script}"""


# ---------- 阶段3：分镜 ----------
STAGE_3_STORYBOARD = """你是短剧分镜师。将以下剧本转为标准分镜表，输出 Markdown 表格：

| 镜号 | 时长 | 景别 | 画面描述 | 角色动作 | 台词字幕 | 音效配乐 |

硬性要求：
- 每镜 3-8 秒
- 特写镜头占比 ≥ 40%（用于漫剧情绪表达）
- 画面描述可直接作为生图提示词（包含人物、场景、动作、表情）
- 台词字幕与剧本一致，无台词写"无"
- 角色外貌描述必须与全局设定包中的角色资产卡一致，禁止自行改写

剧本内容：
{script_text}"""


# ---------- 阶段4：AI 视频提示词 ----------
STAGE_4_PROMPTS = """你是 AI 视频提示词工程师。为每个分镜生成可直接用于 AI 生图/图生视频的提示词。

硬性要求：
- 公式：景别 + 场景 + 角色特征 + 动作 + 表情 + 风格 + 画质
- 统一以风格前缀开头：{style_prefix}
- 统一以限制词结尾：不要出现多余人物，服装与上一镜一致
- 角色特征必须引用下方「角色资产卡」中的外貌锚点与一致性 ID，禁止自行改写锚点特征
- 输出 Markdown 表格：| 镜号 | 提示词 |

角色资产卡（一致性锚点，必须引用）：
{asset_cards}
分镜表：
{storyboard_text}"""


SCORE_PROMPT = """你是资深短剧制片人兼编剧导师，为以下剧本专业评分。满分 100 分，按 8 个维度逐一评分，输出 Markdown 表格：

| 维度 | 得分(0-100) | 评语 | 改进建议 |

维度：
1. 开场钩子：黄金 3 秒是否抓人
2. 叙事节奏：每 30 秒是否有新信息点/冲突升级
3. 冲突设计：冲突强度与递进
4. 结尾悬念：是否勾引下一集
5. 台词质量：每句 ≤15 字、口语化、有张力
6. 可视觉化：心理描写是否转为动作/画外音
7. 人设一致性：人物动机与行为是否统一
8. 爆款潜力：对标抖音/红果短剧爆款标准

表格之后另起一段给出：**总分：XX/100**、一句话总结、TOP3 改进优先级（编号列表）。评语必须具体，不得空泛。

剧本内容：
{script}"""


def _director_block(director):
    """导演指令卡 -> 注入块；无则空"""
    d = (director or "").strip()
    if not d:
        return ""
    return d


def build_prompt(stage, payload):
    """根据阶段与前端传入参数构造 user prompt"""
    stage = str(stage)
    if stage == "0":
        return STAGE_0_DIRECTOR.format(
            novel_name=payload.get("novel_name", "未命名"),
            user_notes=payload.get("user_notes", "（无额外偏好，按通用爆款短剧标准）"),
        )
    if stage == "1":
        return STAGE_1_DECOMPOSE.format(novel_text=payload.get("novel_text", ""))
    if stage == "1m":
        return STAGE_1_MERGE.format(
            chunk_results=payload.get("chunk_results", ""),
            chapter_count=payload.get("chapter_count", 0),
        )
    if stage == "1p":
        return STAGE_1_PLAN.format(
            episode_count=payload.get("episode_count", 10),
            chapter_count=payload.get("chapter_count", 0),
            setting_pack=payload.get("setting_pack", ""),
        )
    if stage == "2":
        if payload.get("episode_no") is not None:
            return STAGE_2_EPISODE_SCRIPT.format(
                episode_no=payload.get("episode_no", 1),
                episode_title=payload.get("episode_title", "命运的齿轮"),
                tik_duration=payload.get("tik_duration", 3),
                scene_limit=payload.get("scene_limit", 5),
                prev_end_hint=payload.get("prev_end_hint", ""),
                director_block=_director_block(payload.get("director")),
                episode_plan=payload.get("episode_plan", "（未提供本集大纲，请按剧情自然推进）"),
                decompose_result=payload.get("context", ""),
                prev_episode_block=payload.get("prev_episode_block", ""),
                memory_block=payload.get("memory_block", ""),
                novel_segment=payload.get("novel_segment", ""),
            )
        return STAGE_2_SCRIPT.format(
            tik_duration=payload.get("tik_duration", 3),
            scene_limit=payload.get("scene_limit", 5),
            episode_title=payload.get("episode_title", "命运的齿轮"),
            decompose_result=payload.get("context", ""),
        )
    if stage == "3":
        return STAGE_3_STORYBOARD.format(script_text=payload.get("context", ""))
    if stage == "4":
        return STAGE_4_PROMPTS.format(
            style_prefix=payload.get("style_prefix", "电影级质感，8K，超高细节"),
            asset_cards=payload.get("asset_cards", "（未提供角色资产卡，请复用剧本中的人物设定）"),
            storyboard_text=payload.get("context", ""),
        )
    raise ValueError("unknown stage: %s" % stage)


def build_score_prompt(payload):
    """构造剧本评分 prompt"""
    return SCORE_PROMPT.format(script=payload.get("script", ""))


def build_memory_prompt(payload):
    """构造剧集记忆提取 prompt"""
    from memory import EXTRACT_MAX_CHARS
    return STAGE_2_MEMORY_EXTRACT.format(
        episode_no=payload.get("episode_no", 1),
        max_chars=EXTRACT_MAX_CHARS,
        script=payload.get("script", ""),
    )
