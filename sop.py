# -*- coding: utf-8 -*-
"""四阶段 SOP 提示词模板：拆解 -> 剧本 -> 分镜 -> 提示词"""

STAGE_1_DECOMPOSE = """你是资深短剧策划，擅长把小说改编为短视频剧本。请对以下小说内容进行拆解分析，严格按四要素输出：

## 1. 核心人物
列出主要人物：姓名 / 视觉特征（外貌、服饰，便于后续生图保持一致） / 性格 / 动机 / 人物关系

## 2. 核心场景
故事发生的环境、时代背景、关键场景清单

## 3. 核心冲突
列出可视觉化的冲突点（优先动作、对话、事件冲突），标注冲突强度（高/中/低）

## 4. 情绪曲线
用箭头描述全篇情绪走向（如：平淡 → 张力上升 → 爆发 → 悬念）

硬性要求：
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
### 场景1：{场景名}
【地点】【时间】【人物】
动作描述
角色：台词
（画外音）xxx

拆解结果：
{decompose_result}"""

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


def build_prompt(stage, payload):
    """根据阶段与前端传入参数构造 user prompt"""
    stage = str(stage)
    if stage == "1":
        return STAGE_1_DECOMPOSE.format(novel_text=payload.get("novel_text", ""))
    if stage == "2":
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
