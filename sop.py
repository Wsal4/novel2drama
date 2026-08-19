# -*- coding: utf-8 -*-
"""四阶段 SOP 提示词模板：拆解 -> 剧本 -> 分镜 -> 提示词"""

STAGE_1_DECOMPOSE = """你是资深短剧策划，擅长把小说改编为短视频剧本。以下小说内容可能由多个章节合并而成，请整体提炼贯穿性的要素。请对以下小说内容进行拆解分析，严格按四要素输出：

## 1. 核心人物
列出主要人物：姓名 / 视觉特征（外貌、服饰，便于后续生图保持一致） / 性格 / 动机 / 人物关系

## 2. 核心场景
故事发生的环境、时代背景、关键场景清单

## 3. 核心冲突
列出可视觉化的冲突点（优先动作、对话、事件冲突），标注冲突强度（高/中/低）

## 4. 情绪曲线
用箭头描述全篇情绪走向（如：平淡 → 张力上升 → 爆发 → 悬念）

硬性要求：
- 若内容包含多个章节，优先提炼贯穿全书的核心人物/场景/冲突，避免逐章罗列流水账
- 删除无关支线、心理描写、背景说明
- 只保留能转化为画面的内容
- 输出为 Markdown 分节

小说内容：
{novel_text}"""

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


STAGE_2_EPISODE_SCRIPT = """你是爆款短剧编剧。基于小说全局拆解与「第{episode_no}集」对应的小说原文，将小说改编为短剧剧本（第{episode_no}集，单集时长约{tik_duration}分钟）。

硬性要求：
- 本集剧情严格取材于下方「本集小说原文」，不得提前泄露后续情节{prev_end_hint}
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

全局拆解（人物/场景/冲突/情绪，用于人设一致）：
{decompose_result}
{prev_episode_block}
本集小说原文：
{novel_segment}"""

STAGE_3_STORYBOARD = """你是短剧分镜师。将以下剧本转为标准分镜表，输出 Markdown 表格：

| 镜号 | 时长 | 景别 | 画面描述 | 角色动作 | 台词字幕 | 音效配乐 |

硬性要求：
- 每镜 3-8 秒
- 特写镜头占比 ≥ 40%（用于漫剧情绪表达）
- 画面描述可直接作为生图提示词（包含人物、场景、动作、表情）
- 台词字幕与剧本一致，无台词写"无"

剧本内容：
{script_text}"""

STAGE_4_PROMPTS = """你是 AI 视频提示词工程师。为每个分镜生成可直接用于 AI 生图/图生视频的提示词。

硬性要求：
- 公式：景别 + 场景 + 角色特征 + 动作 + 表情 + 风格 + 画质
- 统一以风格前缀开头：{style_prefix}
- 统一以限制词结尾：不要出现多余人物，服装与上一镜一致
- 角色特征保持全片一致（复用阶段1的人物视觉特征）
- 输出 Markdown 表格：| 镜号 | 提示词 |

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


def build_prompt(stage, payload):
    """根据阶段与前端传入参数构造 user prompt"""
    stage = str(stage)
    if stage == "1":
        return STAGE_1_DECOMPOSE.format(novel_text=payload.get("novel_text", ""))
    if stage == "2":
        if payload.get("episode_no") is not None:
            return STAGE_2_EPISODE_SCRIPT.format(
                episode_no=payload.get("episode_no", 1),
                episode_title=payload.get("episode_title", "命运的齿轮"),
                tik_duration=payload.get("tik_duration", 3),
                scene_limit=payload.get("scene_limit", 5),
                prev_end_hint=payload.get("prev_end_hint", ""),
                decompose_result=payload.get("context", ""),
                prev_episode_block=payload.get("prev_episode_block", ""),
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
            storyboard_text=payload.get("context", ""),
        )
    raise ValueError("unknown stage: %s" % stage)


def build_score_prompt(payload):
    """构造剧本评分 prompt"""
    return SCORE_PROMPT.format(script=payload.get("script", ""))
