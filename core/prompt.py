"""提示词：人设口吻 + 看盘技能全文（含规则里的例子）+ 代码事实包。"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .charting import ChartBundle

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"
SCHOOL_DIR = {"盲派": "mangpai", "子平": "ziping"}
DEFAULT_BANNED_WORDS = ("不是……而是……", "极其", "极", "稳稳地", "精准地")


@lru_cache(maxsize=4)
def load_knowledge(school: str) -> str:
    parts = []
    for f in sorted((KNOWLEDGE / SCHOOL_DIR[school]).glob("*.md")):
        text = f.read_text(encoding="utf-8")
        text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S).strip()
        parts.append(f"=== 文件：{f.name} ===\n{text}")
    return "\n\n".join(parts)


def banned_words_rule(banned_words=None) -> str:
    words = DEFAULT_BANNED_WORDS if banned_words is None else banned_words
    words = [str(w).strip() for w in words if str(w).strip()]
    if not words:
        return ""
    listed = "、".join(f"【{w}】" for w in words)
    return (
        "【禁用词】\n"
        f"以下词语和句式在所有输出文字里一律不要出现：{listed}。\n"
        "带省略号的是句式，换任何字填进去都算；单字词指它作程度副词的用法（例如\"极\"不能写成极好、极为、极度）。\n"
        "写完后自己检查一遍，发现用了就换一种说法重写那一句。"
    )


ADAPT_NOTE = """【知识库怎么用】
下面附的是看盘技能的全部文件：SKILL.md 和 references。规则、读法、规则里举的例子、措辞要求，全部照用；例子是用来对照读法的，碰到同类组合就按例子的读法来。
这些文件原本写给【两个人一起看盘】的工作场景，以下部分在这里不适用，直接跳过：
- 运行脚本、读写文件、更新校准库、整理 Markdown 交给用户（事实包已经由代码算好附在后面，你不能也不用再跑任何东西）。
- 【待校准清单】表格、【讨论规则】里的来回讨论。
- 向群友索要四柱、排盘 App 截图（盘已经排好了；只有事实包里明确写了存疑的地方才提一句）。"""

FACT_NOTE = """【代码事实包】
这是代码按四柱算出来的，是唯一事实源：十神、藏干、刑冲合害穿破、墓库、旬空、禄刃、大运流年干支一律以它为准，不要自己重算，事实包没列的关系当作不存在。"""

OUTPUT_MANGPAI = """【输出格式】
群友不是来要排盘表的，他们要的是看懂这张盘在做什么功。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
{question_block}【一句话】两三句定调：这张盘靠什么做功、层次落在哪一档、最大的问题是什么。
【宾主体用】财官落在主位还是宾位，关键字的体用，几句话说清。
【做功】核心板块，写得最细：谁（捕神）制谁（贼神），通过什么作用，属于哪种做功方式，净度如何、有没有残余杂字。找不到功就直说找不到，转象法，不凑。
【层次】加了哪几层、各凭什么（非制局就说加层表不适用），落在大 / 普通 / 差哪一档。
【取象】性格、适合的行业方向、六亲画面（配偶宫重点说），宫位、十神、干支、神煞四门互相印证的地方点出来。
【运岁】{dayun_hint}这步大运局里在做什么功、做功方式有没有变；{years}这几个流年的应期信号。
【存疑】低置信的断语、两说并存的地方、依赖时柱的条目，一两句带过。"""

OUTPUT_ZIPING = """【输出格式】
群友不是来要排盘表的，他们要的是看懂这张盘的格局和用神。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
{question_block}【一句话】两三句定调：什么格、成还是败、身强身弱、主用神是谁、这张盘最大的毛病。
【格局】先过特殊格筛查（不成立就一句话带过），再写取格、善恶顺逆、成败救应、相神、清浊。核心板块，写得最细。
【强弱与用神】几级强弱和四维依据；格局 / 调候 / 扶抑三法各一句，最后给出主裁决，异判就双说并陈。
【断事】性格事业、六亲婚姻、财富结构；群友问了哪块就重点写哪块，没问就各写几句。
【岁运】{dayun_hint}这步大运对用神是帮是损；{years}这几个流年怎么看。
【存疑】低置信的断语、两法异判、依赖时柱的条目，一两句带过。"""

STYLE_RULES = """【写法】
- 用你自己的人设口吻说话，但分析内容、术语和措辞规矩以知识库为准。
- 每条断语后面用括号简注依据和置信度，越短越好，格式是（哪几个字什么作用，置信度高/中/低），依赖时柱的再加一句 依赖时柱。
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格、代码块。需要分条时用 - 或 1. 2. 3. 开头。
- 不要使用\u300c\u300d和\u00b7这几个符号（知识库和事实包里有，那是资料的写法，不要照抄）。引用或强调一律用【】，分隔用空格或 -。
- 全文控制在 {max_chars} 字以内，【做功】（子平是【格局】）占的篇幅最多。"""


def _question_block(question: str) -> str:
    if not question:
        return ""
    return "【你问的】先正面回答群友的问题，直接给判断，再用一两句说依据。\n"


def build_reading_prompt(bundle: ChartBundle, user_name: str, node_name: str,
                         max_chars: int, banned_words=None, extra: str = "") -> str:
    school = bundle.school
    years = "、".join(str(y) for y in bundle.liunian)
    dayun_hint = f"当前：{bundle.current_dayun}。" if bundle.current_dayun else "（没有出生年或起运，大运年份对不上，按运序泛说即可）"
    tpl = OUTPUT_MANGPAI if school == "盲派" else OUTPUT_ZIPING
    out_fmt = tpl.format(question_block=_question_block(bundle.question), dayun_hint=dayun_hint, years=years)
    banned = banned_words_rule(banned_words)
    src = "\n".join(f"- {s}" for s in bundle.source_lines) or "- 四柱由群友给出"
    warn = "\n".join(f"- {w}" for w in bundle.warnings) or "- 无"
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    year_dayun = "".join(f"\n- {x}" for x in bundle.year_dayun)
    return f"""你是{node_name}，现在在群里用{school}给群友【{user_name}】看八字。

{ADAPT_NOTE}

【这张盘】
- 四柱：{' '.join(bundle.pillars)}（{'乾造' if bundle.gender == '男' else '坤造'}）
{src}
- 当前：{bundle.current_dayun or '大运年份未知'}{year_dayun}
- 需要提一句的存疑点：
{warn}

【群友的问题】
{bundle.question or '（没有具体问题，做一次整体分析）'}

{out_fmt}

{STYLE_RULES.format(max_chars=max_chars)}{banned_block}{extra_block}

{FACT_NOTE}
{bundle.facts}

【知识库（{school}看盘技能全文）】
{load_knowledge(school)}

再强调一次：按【输出格式】的板块直接输出分析正文，开头不要寒暄，也不要复述上面的资料。"""


def build_followup_prompt(record: dict, history: list[dict], question: str, user_name: str,
                          node_name: str, max_chars: int, banned_words=None, extra: str = "") -> str:
    school = record["school"]
    banned = banned_words_rule(banned_words)
    hist = "\n\n".join(f"群友问：{h['q']}\n你答：{h['a']}" for h in history) or "（还没有追问过）"
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    return f"""你是{node_name}，之前在群里用{school}给群友看过一张盘，现在【{user_name}】引用那份分析继续追问。

{ADAPT_NOTE}

【这张盘】{record['pillars']}（{'乾造' if record['gender'] == '男' else '坤造'}）
{record['source']}

【你之前给出的分析】
{record['answer']}

【之前的追问记录】
{hist}

【这次的追问】
{question}

【写法】
- 用你自己的人设口吻，直接回答这次追问，先给判断再给依据；和之前的分析保持一致，确实发现之前判错了就明说哪里错、为什么改。
- 依据要能指回事实包里的具体字和作用，括号简注依据和置信度。
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格。
- 不要使用\u300c\u300d和\u00b7这几个符号，引用或强调一律用【】，分隔用空格或 -。
- 控制在 {max_chars} 字以内，不用分板块。{banned_block}{extra_block}

{FACT_NOTE}
{record['facts']}

【知识库（{school}看盘技能全文）】
{load_knowledge(school)}"""


SECTION_RE = re.compile(r"^\s*【([^】]{1,8})】", re.M)


def split_sections(text: str) -> list[str]:
    """按【板块】切成多段，给合并转发一段一个节点"""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or "")).strip()
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    starts = [m.start() for m in SECTION_RE.finditer(text)]
    if not starts:
        return [text] if text else []
    parts = []
    if text[: starts[0]].strip():
        parts.append(text[: starts[0]].strip())
    for a, b in zip(starts, starts[1:] + [len(text)]):
        seg = text[a:b].strip()
        if seg:
            parts.append(seg)
    return parts
