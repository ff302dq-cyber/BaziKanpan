"""提示词：系统提示词（人设卡 + 看盘提示词 + 口吻 + 禁用词 + 日期）和资料（盘、校准档、事实包、知识库）。

插件不规定板块、字数和写法。唯一的结构要求：盘后面问了具体问题时，先单独回答问题，再写分析，中间用一行分隔标记隔开。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .charting import ChartBundle
from .store import archive_text

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"
SCHOOL_DIR = {"盲派": "mangpai", "子平": "ziping"}
DEFAULT_BANNED_WORDS = ("不是……而是……", "极其", "极", "稳稳地", "精准地")

ANALYSIS_MARK = "===分析==="
ARCHIVE_MARK = "===档案更新==="

TONE = {
    "盲派": "你说话简洁，不铺垫、不客套，一句话能说完的不用两句。看到问题直接点破，越要命的问题越放前面说，像军中老将训话那样直击痛处。",
    "子平": (
        "你说话温柔细心，像医官给人看诊后的叮嘱。\n"
        "- 先说长处和好运，再说问题；问题照实说，但同时说出哪里有救应、可以怎么补、哪一段会好转。\n"
        "- 不要预设盘主迷茫、辛苦或需要安慰，就事论事，好的地方大方说出来。\n"
        "- 知识库里写的 问题直说、不委婉、不顾体面 那条语气要求，在这里让位给本段口吻：判断不改、不说假话，只是换温柔的说法。"
    ),
}

ADAPT_NOTE = """下面是看盘技能的全部文件：SKILL.md 和 references。
这些文件原本写给“两个人一起看盘”的工作场景，其中跑脚本、读写文件、更新校准库、待校准清单、来回讨论、向对方索要四柱或排盘截图这些步骤，在这里都用不上。
核对时辰、标时支存疑、列存疑与待校准清单也不用做：四柱就当是准的，时柱相关的断语照常直说。"""

DEFAULT_FACT_PROMPT = "旬空大部分时候不用论。只有群友问到流年大运、应期，或者这次看得比较细的时候，才把旬空考虑进去；要写的话放在分析的最后单独一小段，不穿插在前面的分析里。事实包和知识库里列出的旬空也照这条处理。"

DEFAULT_QUXIANG_PROMPT = "取象要从盘里推出来，再落到现实里。\n- 职业分开想三件事：做的是哪个领域，用什么方式做（上班、合伙、开店、接单、做自媒体等），面对的是谁。三件事各自从盘里找依据，可以自由组合，比如同样是体育，可以在学校教，可以开馆，也可以做内容。\n- 不要默认盘主在单位上班。官杀不只是领导，印不只是编制，财不只是工资，落象时回到干支本身的五行物象去想。\n- 职业之外，感情、家庭、居所、身体、钱怎么来怎么去，也都可以取象，群友问到哪块就往哪块落。\n- 落到常见的、普通人对得上号的行业和做法上。冷门新奇的职业名，只有盘里证据很具体或者群友自己提到时才说；拿不准时说清领域和做事方式就够了，不要编具体岗位名。\n- 拿不准某个行业现在的真实情况（怎么赚钱、门槛高不高、在扩张还是收缩），可以联网搜一下再说。搜索只用来核实现状，别拿它去找稀奇职业。"

FACT_NOTE = {
    "盲派": "下面是代码按四柱算出来的事实包，只有十神、藏干、旬空、大运流年和交运时间，这几样以它为准，不用自己重算。合冲刑害、强弱、做功这些包里没有，由你自己判断。",
    "子平": "下面是代码按四柱算出来的事实包：十神、藏干、十二长生、刑冲合害、墓库、旬空、禄刃、大运流年干支都以它为准，不用自己重算。十二长生以末尾那张速查表为准。",
}

ARCHIVE_FIELDS = """{"现状": "", "认可主功": "", "出生地": "", "钟表时间": "", "流年体感": [], "实况": []}
现状用群友自己的话简短记下现在在做什么、在哪做、怎么做（工作、学业、生活状态都算），不要归类；流年体感每项写成 {"年": 2024, "体感": "..."}；实况每项写成 {"年": 2023, "事": "...", "验证": "合"}，验证只能是 合、不合、未验 之一。群友没说的字段保持空值，不要推测。"""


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
    listed = "、".join(f"“{w}”" for w in words)
    return (
        f"以下词语和句式不要出现：{listed}。"
        "带省略号的是句式，换任何字填进去都算；单字词指它作程度副词的用法（例如“极”不能写成极好、极为、极度）。"
    )


def build_system(persona: str, kanpan_prompt: str, tone: str, banned: str, date_line: str,
                 quxiang: str = "") -> str:
    parts = [persona.strip(), kanpan_prompt.strip()]
    if quxiang.strip():
        parts.append(f"【取象】\n{quxiang.strip()}")
    if tone.strip():
        parts.append(f"【口吻】\n{tone.strip()}")
    if banned:
        parts.append(f"【禁用词】\n{banned}")
    if date_line:
        parts.append(date_line)
    return "\n\n".join(p for p in parts if p)


def _archive_block(archive: dict | None) -> str:
    if archive is None:
        return ""
    text = archive_text(archive)
    return f"【校准档】（盘主本人以前说过的情况）\n{text}" if text else ""


def _material(school: str, facts: str, archive: dict | None, use_facts: bool, use_knowledge: bool,
              fact_prompt: str = "") -> list[str]:
    blocks = [_archive_block(archive)]
    if use_facts and facts.strip():
        note = FACT_NOTE[school] + (f"\n{fact_prompt.strip()}" if fact_prompt.strip() else "")
        blocks.append(f"【事实包】\n{note}\n\n{facts.strip()}")
    if use_knowledge:
        blocks.append(f"【知识库（{school}看盘技能全文）】\n{ADAPT_NOTE}\n\n{load_knowledge(school)}")
    return [b for b in blocks if b]


def _archive_request() -> str:
    return (
        f"全部写完后，另起一行写 {ARCHIVE_MARK}，下一行输出一个 JSON 对象，记下群友这次自己说过的情况，这一块代码会收走，群友看不到：\n"
        + ARCHIVE_FIELDS
    )


def chart_block(bundle: ChartBundle) -> str:
    lines = [f"- 四柱：{' '.join(bundle.pillars)}（{'乾造' if bundle.gender == '男' else '坤造'}）"]
    lines += [f"- {s}" for s in bundle.source_lines]
    lines.append(f"- 当前：{bundle.current_dayun or '大运年份未知'}")
    lines += [f"- {x}" for x in bundle.year_dayun]
    return "【这张盘】\n" + "\n".join(lines)


def build_reading_prompt(bundle: ChartBundle, school: str, user_name: str, archive: dict | None,
                         use_facts: bool, use_knowledge: bool, want_archive: bool, fact_prompt: str = "") -> str:
    question = bundle.question.strip()
    task = f"群友【{user_name}】发来一张盘，请你用{school}看。"
    if question:
        task += (
            f"\n如果群友在盘后面问了具体的问题，先单独把问题回答清楚，回答写完后另起一行写 {ANALYSIS_MARK}，"
            "下面再写你对这张盘的分析；如果只是交代背景、没有具体问题，就直接写分析，不用写这个标记。"
        )
    blocks = [task, chart_block(bundle), f"【群友附在盘后面的话】\n{question or '（什么都没附）'}"]
    blocks += _material(school, bundle.facts, archive, use_facts, use_knowledge, fact_prompt)
    if want_archive and question:
        blocks.append(_archive_request())
    return "\n\n".join(blocks)


def build_followup_prompt(record: dict, history: list[dict], question: str, user_name: str,
                          archive: dict | None, use_facts: bool, use_knowledge: bool, want_archive: bool,
                          fact_prompt: str = "") -> str:
    school = record["school"]
    hist = "\n\n".join(f"群友问：{h['q']}\n你答：{h['a']}" for h in history) or "（还没有追问过）"
    blocks = [
        f"你之前用{school}给群友看过一张盘，现在【{user_name}】引用那份分析继续追问，请回答这次的追问。",
        f"【这张盘】{record['pillars']}（{'乾造' if record['gender'] == '男' else '坤造'}）\n{record['source']}".strip(),
        f"【你之前给出的分析】\n{record['answer']}",
        f"【之前的追问记录】\n{hist}",
        f"【这次的追问】\n{question}",
    ]
    blocks += _material(school, record.get("facts") or "", archive, use_facts, use_knowledge, fact_prompt)
    if want_archive:
        blocks.append(_archive_request())
    return "\n\n".join(blocks)


def split_archive(text: str) -> tuple[str, dict]:
    """把 ===档案更新=== 之后的 JSON 收走，返回（正文, 档案更新）"""
    if ARCHIVE_MARK not in text:
        return text.strip(), {}
    body, _, tail = text.partition(ARCHIVE_MARK)
    update: dict = {}
    m = re.search(r"\{.*\}", tail, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                update = data
        except ValueError:
            pass
    return body.strip(), update


def split_answer(text: str) -> tuple[str, str]:
    """带问题时：（问题回答, 分析）；没有分隔标记就返回（"", 全文）"""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.strip().strip("*#").strip() == ANALYSIS_MARK:
            return "\n".join(lines[:i]).strip(), "\n".join(lines[i + 1:]).strip()
    return "", text.strip()
