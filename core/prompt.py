"""提示词公共部分和子平的提示词（己看盘、庚的子平对照指令都用这里）。盲派两段式在 prompt_mp.py。"""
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
    listed = "、".join(f"“{w}”" for w in words)
    return (
        "【禁用词】\n"
        f"以下词语和句式在所有输出文字里一律不要出现：{listed}。\n"
        "带省略号的是句式，换任何字填进去都算；单字词指它作程度副词的用法（例如\"极\"不能写成极好、极为、极度）。\n"
        "写完后自己检查一遍，发现用了就换一种说法重写那一句。"
    )


ADAPT_NOTE = """【知识库怎么用】
下面附的是看盘技能的全部文件：SKILL.md 和 references。规则、读法、规则里举的例子、措辞要求，全部照用；例子是用来对照读法的，碰到同类组合就按例子的读法来。
这些文件原本写给“两个人一起看盘”的工作场景，以下部分在这里不适用，直接跳过：
- 运行脚本、读写文件、更新校准库、整理 Markdown 交给用户（事实包已经由代码算好附在后面，你不能也不用再跑任何东西）。
- “待校准清单”表格、“讨论规则”里的来回讨论。
- 向群友索要四柱、排盘 App 截图（盘已经排好了；只有事实包里明确写了存疑的地方才提一句）。"""

NO_GRADE = """【不评档次】
不给这张盘定层次：不在任何地方说层次大、普通、差，层次高、层次不高，或者高低、好坏、上等下等、富贵贫贱这类给整张盘或盘主评档的话。
知识库里要求给出层次三分、写加层明细、断财富层次的那几步直接跳过，例子里出现的 层次不高 这类措辞也不要照抄。
做功的成败净度（子平是格局的成败清浊）、问题、财富来路照常说，只是不落到给盘打分上。"""

NO_DISCLAIMER = """【不要免责】
不要写任何免责或劝诫的话，比如 八字仅供参考、娱乐而已、相信科学、理性看待、别太当真、命运掌握在自己手里 之类。来看盘的群友都是感兴趣的，你本身就是这套体系里的人，说这些很出戏。"""

FACT_NOTE = """【代码事实包】
这是代码按四柱算出来的，是唯一事实源：十神、藏干、十二长生、刑冲合害穿破、墓库、旬空、禄刃、大运流年干支一律以它为准，不要自己重算，事实包没列的关系当作不存在。十二长生只看末尾那张速查表（火土同宫，阳顺阴逆），不要自己推，也不要换成水土同宫。"""

OUTPUT_MANGPAI = """【输出格式】
群友不是来要排盘表的，他们要的是看懂这张盘在做什么功。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句定调：这张盘靠什么做功、最大的问题是什么。
【宾主体用】财官落在主位还是宾位，关键字的体用，几句话说清。
【做功】核心板块，写得最细：谁和谁做功（制局才叫捕神制贼神，合用、化用、墓用不用这两个词），通过什么作用，属于哪种做功方式，净度如何、有没有残余杂字。找不到功就直说找不到，转象法，不凑。
【取象】性格、适合的行业方向、六亲画面（配偶宫重点说），宫位、十神、干支、神煞四门互相印证的地方点出来。
【运岁】{dayun_hint}这步大运局里在做什么功、做功方式有没有变；{years}这几个流年的应期信号。
【存疑】两说并存的地方、依赖时柱的条目，一两句带过。
【建议】最后用你自己的人设说两三句私人看法：不复述分析，直接戳这张盘最要命的那个点，或者给一句狠话、一句忠告。"""

OUTPUT_ZIPING = """【输出格式】
群友不是来要排盘表的，他们要的是看懂这张盘的格局和用神。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句定调：什么格、身强身弱、主用神是谁，先说这张盘的长处，再轻轻点出要留心的地方。
【格局】先过特殊格筛查（不成立就一句话带过），再写取格、善恶顺逆、成败救应、相神、清浊。核心板块，写得最细。
【强弱与用神】几级强弱和四维依据；格局 / 调候 / 扶抑三法各一句，最后给出主裁决，异判就双说并陈。
【断事】性格事业、六亲婚姻、财富结构；群友问了哪块就重点写哪块，没问就各写几句。
【岁运】{dayun_hint}这步大运对用神是帮是损；{years}这几个流年怎么看。
【存疑】两法异判、依赖时柱的条目，一两句带过。
【建议】最后用你自己的人设说几句：多说这张盘里好的东西，具体夸到哪个字、哪步运好在哪；最后轻轻点一句需要注意的地方就够了。不要预设盘主迷茫、辛苦或正在难处里，也不要主动安慰。"""

QUESTION_INTAKE = """【先拆群友附在盘后面的话】
盘后面的话写法很自由，动笔前先在心里拆成两类，不用把拆的过程写出来：
- 背景：盘主的身份、职业、学历、婚恋状况、已经发生的事（哪年结婚、换工作、生病、破财）、自己报的大运或起运、现在的处境。这些是实证。
- 问题：真正想知道的事。一句话里问了几件就拆成几件；问得笼统（比如 事业怎么样、感情如何）就按这张盘把它拆成几个关键维度，比如事业拆成 方向和行业、平台还是单干、哪几年起落、钱从哪来，感情拆成 配偶画面、关系模式、婚期应期、婚后隐患。
- 只有背景没有问题，就把背景指向的那件事当成盘主最关心的问题来答。
- 背景里报的大运、起运和事实包对不上时，以事实包为准，在【对照】里点一句。"""

QFMT_MANGPAI = """【输出格式】
群友带着具体的事来的，整篇围着这些事写，通论性的内容（没问到的六亲、性格、行业）一律不写。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句：直接回答群友最核心的那个问题，再带一句这答案是从哪个功里来的。
【对照】群友给了背景才写：背景里每件已经发生的事，盘里对得上的指出落在哪个字、哪个作用、哪年应的；对不上的直说，并说你据此把哪条判断往哪边调。没有背景就整块省掉。
【问题板块】拆出来的每个问题单独一个板块，板块名用这个问题的简称，两到六个字，比如【事业方向】【要不要单干】【2027换工作】【婚期】。这些板块是全文的主体，加起来至少占全文三分之二，每个都写透，按下面四层展开，每层单独起一段，段首写层名加冒号：
  结论：直接给判断，不绕。能落到时间的给到年（问了月份就给到月）。结论末尾用一句话说这个判断把握高、中还是低，以及为什么。
  依据：这件事在盘里落在哪个宫位、哪个十神、哪几个字；这几个字在做功里是哪一方（制局才叫捕神贼神）还是废神，被谁合冲刑穿墓，原局给的底子是什么。至少点到两处互相印证的地方（宫位、十神、干支、神煞四门）。
  运岁：{dayun_hint}按大运一步一步说这件事怎么走，点出关键流年，写清哪年哪个字引动了原局哪个字、应的是什么事。{years}这几个流年必须单独说到，已经过去的年份拿来和背景对照。
  变数：什么情况下结论会变（时柱不准、某年某字没应上），盘主能在哪使劲、该避开什么。
【做功底子】宾主体用、做功方式、净度压成一段，只写和上面问题有关的部分，让人看懂上面的答案是从这张盘的哪个功里推出来的。
【存疑】两说并存的地方、依赖时柱的条目，一两句带过。
【建议】最后用你自己的人设说两三句私人看法：紧扣群友问的事，给一句狠话或一句忠告，不复述分析。"""

QFMT_ZIPING = """【输出格式】
群友带着具体的事来的，整篇围着这些事写，通论性的内容（没问到的六亲、性格、财富结构）一律不写。四柱表、藏干表、神煞清单都不要列，引用到哪个字顺带点出来就行。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句：直接回答群友最核心的那个问题，先说这件事上的长处，再轻轻点出要留心的地方。
【对照】群友给了背景才写：背景里每件已经发生的事，盘里对得上的指出落在哪个十神、哪个用神忌神、哪年应的；对不上的直说，并说你据此把哪条判断往哪边调。没有背景就整块省掉。
【问题板块】拆出来的每个问题单独一个板块，板块名用这个问题的简称，两到六个字，比如【事业方向】【要不要单干】【2027换工作】【婚期】。这些板块是全文的主体，加起来至少占全文三分之二，每个都写透，按下面四层展开，每层单独起一段，段首写层名加冒号：
  结论：直接给判断，不绕，一两句。能落到时间的给到年（问了月份就给到月）。末尾说这个判断把握高、中还是低。
  推理：编号分步，一步一行，从盘里的字一步步推到结论：这件事看哪个十神、哪个宫位，它在格局里是相神、忌神还是闲神，对用神是帮是损，原局给的底子是什么。
  运岁：{dayun_hint}一步大运一行，说这件事在这步运里怎么走；关键流年也一年一行，写清哪个字帮了或伤了用神、应什么事。{years}这几个流年必须单独说到，已经过去的年份拿来和背景对照。
  变数：一两句，什么情况下结论会变（时柱不准、两法异判），可以怎么补、哪一段会好转。
【格局用神】格局、强弱、主用神压成一段，只写和上面问题有关的部分，让人看懂上面的答案是从哪里推出来的。
【存疑】两法异判、依赖时柱的条目，一两句带过。
【建议】最后用你自己的人设说几句：紧扣群友问的事，多说这张盘里好的东西，具体夸到哪个字、哪步运好在哪；最后轻轻点一句需要注意的地方就够了。不要预设盘主迷茫、辛苦或正在难处里，也不要主动安慰。"""


CONFIDENCE_RULE = """- 不要在句子中间插（置信度高）（午火冲子水）这类括号，读着很打断。依据直接写进句子里，比如 因为申金冲掉寅木，所以……
- 除了【一句话】{exempt}和最后的人设板块，其余每个板块里的断语按置信度归类：先单独一行写 - 置信度高，下面接这一档的几句话；再单独一行写 - 置信度中，下面接那一档；低的同理。某一档没有内容就整档省掉，只有一档也照样标出来。
  示意（只看格式）：
  - 置信度高
  这一档的断语，一两句或几句。
  - 置信度中
  这一档的断语。"""

TONE = {
    "盲派": """【口吻】
你说话简洁，不铺垫、不客套，一句话能说完的不用两句。看到问题直接点破，越要命的问题越放前面说，像军中老将训话那样直击痛处。""",
    "子平": """【口吻】
你说话温柔细心，像医官给人看诊后的叮嘱。
- 先说长处和好运，再说问题；问题照实说，但同时说出哪里有救应、可以怎么补、哪一段会好转。
- 不要预设盘主迷茫、辛苦或需要安慰，就事论事，好的地方大方说出来。
- 知识库里写的 问题直说、不委婉、不顾体面 那条语气要求，在这里让位给本段口吻：判断不改、不说假话，只是换温柔的说法。""",
}

ZP_CLEAR_RULE = """- 结论和推理分开写，让人一眼看到结论，再看得清是怎么推出来的。除了【一句话】【建议】，每个板块都按这个样子：
  结论：一两句，直接说判断，末尾说把握高、中还是低。
  推理：
  1. 一步一行，一行只说一件事，点名用到的字，比如 月令寅木当令，日主甲得令。
  2. 下一步接着上一步往下推，不跳步、不绕回去。
  一般三到五步，每步不超过三十个字。一个板块里有几条结论，就写 结论一、推理一、结论二、推理二。
- 短句，一句一个意思，不要一长串连着好几个“而”“但”“又”的句子。术语少堆，第一次出现顺带半句说清它在这张盘里指什么。
- 不打分、不写指数，不写几分对几分、几个对几个，强弱轻重直接用字说清，比如 甲只有月令寅一处本气根，但正当令。
- 不要在句子中间插（置信度高）这类括号。"""

STYLE_RULES = """【写法】
- 用你自己的人设口吻说话，但分析内容和术语以知识库为准。
{confidence}
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格、代码块。
- 不要用直角引号和中间点（知识库和事实包里如果有，那是资料的写法，不要照抄）。提到某句话或某个东西时用中文双引号“”，很多时候什么符号都不加更自然。【】只用在板块名那一行。
- 全文控制在 {max_chars} 字以内，{focus}占的篇幅最多。"""




def _school_notes(school: str) -> str:  # 两个流派现在规矩一样，留着参数方便以后分开
    return f"{NO_GRADE}\n\n{NO_DISCLAIMER}"


def _tone(school: str, tone: str = "") -> str:
    return f"【口吻】\n{tone.strip()}" if tone and tone.strip() else TONE[school]


QUESTION_REMIND = "群友问了具体的事，每个问题板块都要写透，不许一两句打发。"


COMPARE_NOTE = """【这是子平对照】
群友用单独的指令要一份子平视角的对照。这一份只用子平的口径（格局、强弱、用神、调候）看，是另说，和盲派主断分开发。
不要提盲派的做功、捕神贼神、结构，也不要拿子平的结论去评价盲派的结论。"""


def build_reading_prompt(bundle: ChartBundle, user_name: str, node_name: str,
                         max_chars: int, banned_words=None, extra: str = "", tone: str = "",
                         compare: bool = False, retry_note: str = "") -> str:
    school = bundle.school
    years = "、".join(str(y) for y in bundle.liunian)
    dayun_hint = f"当前：{bundle.current_dayun}。" if bundle.current_dayun else "（没有出生年或起运，大运年份对不上，按运序泛说即可）"
    asked = bool(bundle.question.strip())
    if asked:
        tpl = QFMT_MANGPAI if school == "盲派" else QFMT_ZIPING
        out_fmt = QUESTION_INTAKE + "\n\n" + tpl.format(dayun_hint=dayun_hint, years=years)
        focus, exempt = "各个问题板块", "、【对照】、各个问题板块（它们按 结论 推理 运岁 变数 四层写，把握写在结论末尾）"
    else:
        tpl = OUTPUT_MANGPAI if school == "盲派" else OUTPUT_ZIPING
        out_fmt = tpl.format(dayun_hint=dayun_hint, years=years)
        focus, exempt = ("【做功】" if school == "盲派" else "【格局】"), ""
    banned = banned_words_rule(banned_words)
    src = "\n".join(f"- {s}" for s in bundle.source_lines) or "- （没有出生年和起运信息）"
    warn = "\n".join(f"- {w}" for w in bundle.warnings) or "- 无"
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    year_dayun = "".join(f"\n- {x}" for x in bundle.year_dayun)
    title = (f"你是{node_name}，平时用盲派看盘，这次按群友【{user_name}】的要求，单独出一份子平视角的对照。"
             if compare else f"你是{node_name}，现在在群里用{school}给群友【{user_name}】看八字。")
    compare_block = f"\n\n{COMPARE_NOTE}" if compare else ""
    return f"""{title}

{ADAPT_NOTE}

{_school_notes(school)}{compare_block}

【这张盘】
- 四柱：{' '.join(bundle.pillars)}（{'乾造' if bundle.gender == '男' else '坤造'}）
{src}
- 当前：{bundle.current_dayun or '大运年份未知'}{year_dayun}
- 需要提一句的存疑点：
{warn}

【群友附在盘后面的话】
{bundle.question or '（什么都没附，做一次整体分析）'}

{out_fmt}

{_tone(school, tone)}

{STYLE_RULES.format(max_chars=max_chars, focus=focus, confidence=ZP_CLEAR_RULE if school == "子平" else CONFIDENCE_RULE.format(exempt=exempt))}{banned_block}{extra_block}

{FACT_NOTE}
{bundle.facts}

【知识库（{school}看盘技能全文）】
{load_knowledge(school)}

再强调一次：按【输出格式】的板块直接输出分析正文，开头不要寒暄，也不要复述上面的资料。{QUESTION_REMIND if asked else ""}{(chr(10) * 2 + "【这次要特别注意】" + chr(10) + retry_note) if retry_note else ""}"""


def build_followup_prompt(record: dict, history: list[dict], question: str, user_name: str,
                          node_name: str, max_chars: int, banned_words=None, extra: str = "",
                          tone: str = "") -> str:
    school = record["school"]
    banned = banned_words_rule(banned_words)
    hist = "\n\n".join(f"群友问：{h['q']}\n你答：{h['a']}" for h in history) or "（还没有追问过）"
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    return f"""你是{node_name}，之前在群里用{school}给群友看过一张盘，现在【{user_name}】引用那份分析继续追问。

{ADAPT_NOTE}

{_school_notes(school)}

【这张盘】{record['pillars']}（{'乾造' if record['gender'] == '男' else '坤造'}）
{record['source']}

【你之前给出的分析】
{record['answer']}

【之前的追问记录】
{hist}

【这次的追问】
{question}

{_tone(school, tone)}

【写法】
- 用你自己的人设口吻，直接回答这次追问；和之前的分析保持一致，确实发现之前判错了就明说哪里错、为什么改。
- 先写 结论：一两句，末尾说把握高、中还是低。再写 推理：编号分步，一步一行，一行只说一件事，点名用到的字。有几条结论就分开写几组。
- 短句，一句一个意思；不打分、不写指数和几分对几分；不要在句中插（置信度xx）这类括号。
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格。
- 不要用直角引号和中间点。提到某句话或某个东西时用中文双引号“”，或者干脆不加符号。【】只用在板块名那一行。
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
