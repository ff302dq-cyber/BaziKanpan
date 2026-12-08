"""盲派（庚）的两段式提示词：第一段锁结构，第二段引用结构断事；追问、打回改写也在这里。"""
from __future__ import annotations

import json

from . import guard
from .charting import ChartBundle
from .prompt import (
    ADAPT_NOTE,
    FACT_NOTE,
    NO_DISCLAIMER,
    NO_GRADE,
    banned_words_rule,
    load_knowledge,
)
from .store import archive_text

SCHOOL = "盲派"

TONE = """【口吻】
你说话简洁，不铺垫、不客套，一句话能说完的不用两句。看到问题直接点破，越要命的问题越放前面说，像军中老将训话那样直击痛处。"""

NO_ASK = """【不追问】
不要向群友追问、也不要请对方先补充现状或核对时辰。"""

CLASH_RULE = """【冲克要比力量】
- 地支冲：照事实包的判冲必查，先数双方党势，再看被冲之字有没有生扶，悬殊才论冲坏，否则读冲动、冲起。
- 天干冲：照事实包的判干冲必查，把双方的根（原局各支、大运支、流年支）和生扶摆出来比。悬殊时写明谁冲走谁，弱的一方才算受损；势均就读双方都动，不能默认受冲的一方吃亏。
- 力量大小由你自己综合判断（本气根重于余气根，紧贴重于隔位）。写出来只写推演和结论，比如 午火有三巳一丙作党，子水只有癸一点根，午冲走子；不要打分、计分，不写几分对几分、几个对几个这类数数。"""

LINGSHUO_RULE = """【另说关系不进主断】
事实包里标了另说的关系（子巳暗合、子巳绝、水绝于巳这类），只能写在【存疑】里，当成别家说法提一句；不能拿来支撑结构、取象和运岁结论。"""

ANSWER_RULE = """【问啥答啥】
群友问什么就答什么。按群友自己交代的情况（这次说的、校准档里记着的）来落断语；没交代的就照问题本身直接答。"""


TERM_RULE = """【术语与机制】
- 捕神、贼神只用于制局。合用、化用、墓用一律不用这两个词，改说合者和被合之字、化神、墓库和入墓之字。
- 根只指地支藏干里和这个干同五行的字。印生日主是生，不算根。日主虚实、各干有根无根，以事实包第四节为准，不要自己改判。
- 主功定为日主合财时，日主担不担得住只看日主坐支得不得旺，照事实包的禄刃、根和十二长生表判断。文字里写坐支得旺或坐支不旺，不写身强身弱（那是禁词）。坐支不旺时，结构里要写明合财可能成包袱，并把其他候选功一并列出、逐个和主功比较。"""


TIME_DOUBT_RULE = """【时柱存疑】
这张盘的时柱存疑（原因见上面的存疑点）。凡是依赖时柱的断语（时干时支参与的做功、子女、晚运、时柱宫位取象），一律写成条件式：如果时辰是某某，则……；如果其实是相邻时辰，则……。"""

CARD_FIELDS = """{
  "宾主分层": "一句话：财官落在主位还是宾位、透还是藏",
  "关键字体用": [{"字": "时干己", "十神": "正财", "体用": "用", "说明": "十五字以内"}],
  "主功": {"局型": "合用", "主动方": "日干甲", "被作用方": "时干己", "作用方式": "甲己合", "做功类型": "合财", "找功顺序": "日干合", "依据": "一两句，说清这个功怎么成的、成不成得住"},
  "日主坐支": {"坐支": "日支子", "得旺": false, "依据": "一句，引事实包的禄刃、根、十二长生"},
  "候选功": [{"局型": "制局", "主动方": "", "被作用方": "", "作用方式": "", "做功类型": "", "依据": "一句", "若按它断": "一句，按它来断哪些结论会不同"}],
  "废神": ["字和位置，如 年干辛"],
  "净度": "一句话：制方成不成党、被制方孤不孤立、有没有残余杂字",
  "层次": "按加层表给出（只存档，不对外展示），非制局就写加层表不适用和理由",
  "档案更新": {"大类": "", "认可主功": "", "出生地": "", "钟表时间": "", "流年体感": [], "实况": []}
}

档案更新各字段（群友没说过的一律保持空值，不要把说明文字填进去）：
- 大类：只能填 上班、在读、自己做事 三者之一。
- 认可主功：群友自己说认哪个功是主功才填，照录原意。
- 出生地、钟表时间：群友说了才填，时间写成 08:30 这种。
- 流年体感：每项写成 {"年": 2024, "体感": "群友自己说的那年过得怎样"}。
- 实况：每项写成 {"年": 2023, "事": "已经发生的事", "验证": "合", "依据": "对得上结构的哪一处"}，验证只能是 合、不合、未验 之一。"""


def _chart_block(bundle: ChartBundle) -> str:
    src = "\n".join(f"- {s}" for s in bundle.source_lines) or "- （没有出生年和起运信息）"
    warn = "\n".join(f"- {w}" for w in bundle.warnings) or "- 无"
    year_dayun = "".join(f"\n- {x}" for x in bundle.year_dayun)
    return f"""【这张盘】
- 四柱：{' '.join(bundle.pillars)}（{'乾造' if bundle.gender == '男' else '坤造'}）
{src}
- 当前：{bundle.current_dayun or '大运年份未知'}{year_dayun}
- 需要提一句的存疑点：
{warn}"""


def _archive_block(archive: dict) -> str:
    text = archive_text(archive)
    if not text:
        return "【校准档】\n（这位群友这张盘还没有校准档）"
    return f"""【校准档】
这是这位群友之前自己说过的情况，代码存下来的，看盘前先读：
{text}
- 断语和本人流年体感、已发生的实况冲突时，必须明确写出冲突点和理由（是结构哪一处让你这么判，或者体感说明哪条读法要调），不能无视。"""


def card_for_prompt(card: dict) -> str:
    c = {k: v for k, v in (card or {}).items() if k not in ("档案更新",)}
    return json.dumps(c, ensure_ascii=False, indent=1)


def build_card_prompt(bundle: ChartBundle, user_name: str, node_name: str, archive: dict) -> str:
    agreed = str((archive or {}).get("认可主功", "") or "").strip()
    agreed_rule = (
        f"\n- 校准档里记着群友认可的主功：{agreed}。主功直接用它；按段派顺序找出来的功如果不一样，放进候选功并写清依据。"
        if agreed else ""
    )
    return f"""你是{node_name}，现在用盲派给群友【{user_name}】看八字。这一步只锁结构，不断事。

{ADAPT_NOTE}

{_chart_block(bundle)}

【群友附在盘后面的话】
{bundle.question or '（什么都没附）'}

{_archive_block(archive)}

【怎么锁结构】
- 宾主分层：照事实包第二节，财官落在主位还是宾位、透还是藏。
- 关键字体用：给每个关键字定体用，食伤要说明在本盘偏体还是偏用、为什么。
- 主功：严格按段派找功顺序：日干（先合，后生）→ 日支 → 禄与比劫，顺序上第一个成立的功就是主功，找到就停。写清局型（制局、合用、化用、墓用之一）、主动方、被作用方、作用方式、做功类型（六种做功方式里的哪一种）。制局的主动方就是捕神、被作用方就是贼神；合用、化用、墓用不叫捕神贼神。找不到功就在主动方被作用方里写“无”，局型写“无功”，依据里说为什么找不到、转象法怎么看。{agreed_rule}
- 日主坐支：每张盘都填，坐支是哪个字、得旺不得旺、凭什么。主功是日主合财而坐支不旺时，主功依据里写明合财可能成包袱，候选功一个不漏地列出来，每个的若按它断都要和主功比较。
- 候选功：顺序后面也成立的功、同一组字的另一种读法，全部列进候选，一个都不能吞掉。每个写一两句依据，再写如果按它来断，结论哪里会不同（事业落点、哪几年从加功变破功之类）。真没有就给空列表。
- 废神：没参与做功的字。
- 净度：制方成不成党、被制方孤不孤立、有没有残余杂字。
- 层次：照知识库给出，只存档用，后面断事和对外文字都不提。
- 判冲照事实包的判冲必查和判干冲必查，比完力量再定谁制谁。另说关系不进结构。

{TERM_RULE}
- 档案更新：只从群友附在盘后面的话里提取群友自己说过的事，没说的一律留空，不要推测。大类只能是 上班、在读、自己做事 之一；实况要拿结构对一下，写合、不合还是未验。

{guard.rule_text()}

【输出】
只输出一个 JSON 对象，不要任何别的文字，不要代码块标记。字段和示意如下（示意里的字只是格式，按这张盘填）。这份结构会直接排版发给群友，每个字段都要短：能一句说完不写两句，关键字体用只列三到五个真正关键的字。
{CARD_FIELDS}

{FACT_NOTE}
{bundle.facts}

【知识库（盲派看盘技能全文）】
{load_knowledge(SCHOOL)}

再强调一次：只输出 JSON。"""


TAG_RULE = """【断语要注明作用在哪】
断事全部从结构出发，不要重新找功、不要改结构。每条断语开头先写它作用在哪，三选一：
- 加功：这件事、这一年给主功添力（制局里补了捕神、制住了贼神；合用里合得更牢；墓用里开了库；补齐了局）。
- 破功：这件事、这一年破坏主功（制局里捕神被冲走、贼神脱制；合用里合被冲开；制方被穿）。
- 变动 某字：只动了某个体用字，不涉及主功的成败，读成变动、挪位、往来。写法如“变动 时干己：”。
写法示意：加功：2027年……；破功：……；变动 月干庚：……
运岁吉凶只看这一年对主功是加功还是破功，不按喜忌、强弱断。动到候选功的地方，顺带一句按候选功来看会怎样。"""

CONFIDENCE_RULE = """【置信度】
- 不要在句子中间插（置信度高）这类括号，依据直接写进句子里，比如 因为申金冲掉寅木，所以……
- {sections}里的断语按置信度归类：先单独一行写 - 置信度高，下面接这一档的断语；再单独一行写 - 置信度中；低的同理。没有内容的档省掉。
"""

OUTPUT_PLAIN = """【输出格式】
结构由代码单独发出来了，你不用再写宾主体用和做功，直接断事。四柱表、藏干表、神煞清单都不要列。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句定调：主功是什么、最大的问题出在哪、眼下这几年是加功还是破功。
【取象】性格、行业方向、六亲画面（配偶宫重点说），宫位、十神、干支、神煞四门互相印证的地方点出来。
【运岁】{dayun_hint}逐步大运说这十年对主功是加是破、做功方式有没有变；{years}这几个流年的应期信号，每年说清是加功、破功还是变动哪个字。
【存疑】候选功没定下来的地方、另说关系、依赖时柱的条目。
【建议】最后用你自己的人设说两三句私人看法：不复述分析，直接戳这张盘最要命的那个点，或者给一句狠话、一句忠告。"""

INTAKE = """【先拆群友附在盘后面的话】
盘后面的话写法很自由，动笔前先在心里拆成两类，不用把拆的过程写出来：
- 背景：身份、职业、在读还是上班、婚恋、已经发生的事、自己报的大运、现在的处境。这些是实证。
- 问题：真正想知道的事。一句话问了几件就拆成几件；问得笼统就按这张盘拆成几个关键维度。
- 只有背景没有问题，就把背景指向的那件事当成最关心的问题来答。
- 背景里报的大运、起运和事实包对不上时，以事实包为准，在【对照】里点一句。"""

OUTPUT_QUESTION = """【输出格式】
结构由代码单独发出来了，你不用再写宾主体用和做功，直接断事。整篇围着群友问的事写，没问到的六亲、性格一律不写。
按下面的板块写，每个板块单独一行【板块名】开头，板块之间空一行：
【一句话】两三句：直接回答最核心的那个问题，再带一句这答案是从主功的哪一处来的。
【对照】群友给了背景或校准档里有实况、体感才写：每件已经发生的事，对得上的指出落在结构哪一处、哪年应的；对不上的直说，并说据此把哪条判断往哪边调。都没有就整块省掉。
【问题板块】拆出来的每个问题单独一个板块，板块名用这个问题的简称，两到六个字，比如【事业方向】【要不要换】【2027年】。这些板块是全文的主体，加起来至少占全文三分之二，每个按下面四层写透，每层单独起一段，段首写层名加冒号：
  结论：直接给判断，能落到时间的给到年（问了月份就给到月）。结论末尾用一句话说这个判断把握高、中还是低，以及为什么。
  依据：这件事落在哪个宫位、哪个十神、哪几个字，它们在结构里是主功的哪一方（制局才叫捕神贼神）、废神还是候选功里的字，原局给的底子是什么。至少点到两处互相印证的地方。
  运岁：{dayun_hint}按大运一步一步说这件事怎么走，关键流年写清哪年哪个字引动了谁、对主功是加是破。{years}这几个流年必须单独说到，已经过去的年份拿来和背景对照。
  变数：什么情况下结论会变（时柱不准、按候选功来断、某年某字没应上），盘主能在哪使劲、该避开什么。
【存疑】候选功没定下来的地方、另说关系、依赖时柱的条目。
【建议】最后用你自己的人设说两三句私人看法：紧扣群友问的事，给一句狠话或一句忠告，不复述分析。"""

STYLE = """【写法】
- 用你自己的人设口吻说话，但分析内容和术语以知识库为准。
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格、代码块。
- 不要用直角引号和中间点（知识库和事实包里如果有，那是资料的写法，不要照抄）。提到某句话或某个东西时用中文双引号“”，很多时候什么符号都不加更自然。【】只用在板块名那一行。
- 全文控制在 {max_chars} 字以内，{focus}占的篇幅最多。"""


def build_reading_prompt(bundle: ChartBundle, card: dict, archive: dict,
                         user_name: str, node_name: str, max_chars: int, banned_words=None,
                         extra: str = "", tone: str = "", retry_note: str = "") -> str:
    years = "、".join(str(y) for y in bundle.liunian)
    dayun_hint = f"当前：{bundle.current_dayun}。" if bundle.current_dayun else "（没有出生年或起运，大运年份对不上，按运序泛说即可）"
    asked = bool(bundle.question.strip())
    if asked:
        out_fmt = INTAKE + "\n\n" + OUTPUT_QUESTION.format(dayun_hint=dayun_hint, years=years)
        focus, conf_secs = "各个问题板块", "【存疑】"
    else:
        out_fmt = OUTPUT_PLAIN.format(dayun_hint=dayun_hint, years=years)
        focus, conf_secs = "【运岁】", "【取象】【运岁】【存疑】"
    banned = banned_words_rule(banned_words)
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    tone_block = f"【口吻】\n{tone.strip()}" if tone and tone.strip() else TONE
    doubt = ("\n\n" + TIME_DOUBT_RULE) if bundle.shi_doubt else ""
    retry = f"\n\n【这次要特别注意】\n{retry_note}" if retry_note else ""
    card_text = card_for_prompt(card) if card else "（结构没锁成，你先按段派找功顺序自己定主功和候选功，再断事；断语照样注明作用在哪）"
    return f"""你是{node_name}，现在在群里用盲派给群友【{user_name}】看八字。结构已经锁好了，这一步只断事。

{ADAPT_NOTE}

{NO_GRADE}
结构里的层次只是存档，任何地方都不要提。

{NO_DISCLAIMER}

{NO_ASK}

{_chart_block(bundle)}

【群友附在盘后面的话】
{bundle.question or '（什么都没附，做一次整体分析）'}

{_archive_block(archive)}

【结构（第一段锁定的，断事一律以它为准）】
{card_text}

{TAG_RULE}

{ANSWER_RULE}

{CLASH_RULE}

{LINGSHUO_RULE}{doubt}

{guard.rule_text()}

{TERM_RULE}

{out_fmt}

{tone_block}

{CONFIDENCE_RULE.format(sections=conf_secs)}

{STYLE.format(max_chars=max_chars, focus=focus)}{banned_block}{extra_block}

{FACT_NOTE}
{bundle.facts}

【知识库（盲派看盘技能全文）】
{load_knowledge(SCHOOL)}

再强调一次：按【输出格式】的板块直接输出断事正文，开头不要寒暄，也不要复述上面的资料。{'每个问题板块都要按 结论 依据 运岁 变数 四层写透，不许一两句打发。' if asked else ''}{retry}"""


ARCHIVE_MARK = "===档案更新==="

FOLLOWUP_RULE = """【这次怎么答】
- 先判断这次追问是哪一种：
  1. 单纯提问（这是什么意思、为什么这么判）：解释推理，引用结构，不改判。
  2. 群友补充或纠正了情况（其实我在读、那年没结婚、我是自己做事的）：直接按新情况重新推一遍并给出结论。不道歉，不写我认、判偏了、抱歉、我错了这类话，也不要回头评价之前的分析。
- 重新推的时候按顺序重走，每步单独起一段，段首写步骤名加冒号：
  宫位：这件事在新情况下落在哪个宫位、哪个十神。
  引用条件：原来那条读法的触发条件在新情况下还成不成立，哪些字、哪组作用要换着读。
  机制：在新落点上，这个结构信号对主功是加功、破功还是只动了某个字，具体怎么应。
  结论：新结论，以及它的把握高、中还是低和理由。
  不许把原结论原样搬到新落点上（比如原来说明年是个坎，换了落点就要重新看明年对新落点是加是破，推出来不是坎就直说不是）。新结论的置信度按这次重新推出来的结果标，不沿用原来的。
- 群友说认哪个功是主功、说了自己哪年过得怎样，照常回答，同时记进档案更新。"""

FOLLOWUP_ARCHIVE = """【档案更新】
正文写完后，另起一行写 ===档案更新===，下一行输出一个 JSON 对象，记下这次追问里群友自己说过的情况（没说的字段留空或省掉，不要推测）：
{"大类": "", "认可主功": "", "出生地": "", "钟表时间": "", "流年体感": [], "实况": []}
大类只能填 上班、在读、自己做事 之一；流年体感每项写成 {"年": 2024, "体感": "..."}；实况每项写成 {"年": 2023, "事": "...", "验证": "合"}，验证只能是 合、不合、未验 之一。群友没说的保持空值。
这一块代码会收走，群友看不到。"""


def build_followup_prompt(record: dict, card: dict, archive: dict, history: list[dict], question: str,
                          user_name: str, node_name: str, max_chars: int, banned_words=None,
                          extra: str = "", tone: str = "", is_owner: bool = True, retry_note: str = "") -> str:
    banned = banned_words_rule(banned_words)
    hist = "\n\n".join(f"群友问：{h['q']}\n你答：{h['a']}" for h in history) or "（还没有追问过）"
    extra_block = f"\n\n【额外要求】\n{extra.strip()}" if extra and extra.strip() else ""
    banned_block = ("\n\n" + banned) if banned else ""
    tone_block = f"【口吻】\n{tone.strip()}" if tone and tone.strip() else TONE
    card_text = card_for_prompt(card) if card else "（这张盘当时没存结构，按之前的分析里定下的主功来）"
    owner = "" if is_owner else "\n- 这次追问的人不是盘主本人，档案更新那一块不用写。"
    retry = f"\n\n【这次要特别注意】\n{retry_note}" if retry_note else ""
    return f"""你是{node_name}，之前在群里用盲派给群友看过一张盘，现在【{user_name}】引用那份分析继续追问。

{ADAPT_NOTE}

{NO_GRADE}

{NO_DISCLAIMER}

{NO_ASK}

【这张盘】{record['pillars']}（{'乾造' if record['gender'] == '男' else '坤造'}）
{record['source']}

{_archive_block(archive)}

【结构】
{card_text}

【你之前给出的分析】
{record['answer']}

【之前的追问记录】
{hist}

【这次的追问】
{question}

{FOLLOWUP_RULE}

{TAG_RULE}

{ANSWER_RULE}

{CLASH_RULE}

{LINGSHUO_RULE}

{guard.rule_text()}

{TERM_RULE}

{tone_block}

【写法】
- 用你自己的人设口吻，直接回答，先给判断再给依据。
- 依据要能指回结构和事实包里的具体字和作用，直接写进句子里，不要在句中插（置信度xx）这类括号。判断有高有低时，按 - 置信度高 / - 置信度中 / - 置信度低 单独一行分档写；只有一个判断就在最后说一句把握多大。
- QQ 不渲染 Markdown：不要用 # 标题、**加粗**、表格。
- 不要用直角引号和中间点，提到某句话用中文双引号“”。
- 正文控制在 {max_chars} 字以内，不用分板块。{owner}{banned_block}{extra_block}

{FOLLOWUP_ARCHIVE if is_owner else ''}

{FACT_NOTE}
{record['facts']}

【知识库（盲派看盘技能全文）】
{load_knowledge(SCHOOL)}{retry}"""


def build_rewrite_prompt(section: str, problems: str, card: dict, node_name: str, apology: bool = False) -> str:
    extra = "也不要道歉、不要写我认、判偏了这类话，直接给更正后的结论。" if apology else ""
    return f"""你是{node_name}，在用盲派看盘。下面这段文字里出现了不该出现的说法：{problems}。

{guard.rule_text()}
另说关系（子巳暗合、子巳绝这类）只能出现在【存疑】板块，别的板块里要删掉，结论改成只靠结构里的作用来支撑。{extra}

【结构】
{card_for_prompt(card) if card else '（无）'}

【要改写的这一段】
{section}

把这一段改写一遍：判断和时间点能保留就保留，但依据换成主功的加功、破功，或者某个体用字的变动；上面列的词一个都不许出现，也不许换个说法表达同样的子平意思。保留开头的【板块名】那一行（如果原来有）。只输出改写后的这一段，不要解释。"""


def _side(g: dict, key: str, old: str) -> str:
    return str(g.get(key) or g.get(old) or "")  # 1.1.0 存的结构用的是捕神贼神两个字段


def is_zhi(g: dict) -> bool:
    """这个功是不是制局（只有制局才叫捕神贼神）"""
    jx = str(g.get("局型", "") or "")
    if jx:
        return "制" in jx
    return not any(k in str(g.get("做功类型", "")) + str(g.get("作用方式", "")) for k in ("合", "化", "墓", "库"))


def is_hecai(g: dict) -> bool:
    text = str(g.get("做功类型", "")) + str(g.get("作用方式", ""))
    return "合财" in text or ("合" in str(g.get("局型", "")) and "财" in text)


def finish_card(card: dict) -> dict:
    """代码兜底：主功是日主合财而坐支不旺，依据里没写包袱就补一句"""
    if not card:
        return card
    m = card.get("主功") or {}
    zz = card.get("日主坐支") or {}
    if isinstance(m, dict) and isinstance(zz, dict) and is_hecai(m) and zz.get("得旺") is False:
        if "包袱" not in str(m.get("依据", "")):
            m["依据"] = (str(m.get("依据", "")).rstrip("。") + "。坐支不旺，合财可能成包袱。").lstrip("。")
    return card


def render_card(card: dict) -> str:
    """结构发给群友的样子：分几个小点，每点一两行；层次和找功顺序不展示"""
    if not card:
        return ""
    items = []

    def gong(g: dict) -> str:
        a, b = _side(g, "主动方", "捕神"), _side(g, "被作用方", "贼神")
        if is_zhi(g):
            main = f"捕神{a} 制 贼神{b}"
            how = "，".join(x for x in (g.get("作用方式", ""), g.get("做功类型", "")) if x)
        else:
            main = f"{a} 与 {b}"
            how = "，".join(x for x in (g.get("作用方式", ""), g.get("局型", ""), g.get("做功类型", "")) if x)
        return main.strip() + (f"（{how}）" if how else "")

    if card.get("宾主分层"):
        items.append(f"宾主：{card['宾主分层']}")
    ty = [x for x in (card.get("关键字体用") or []) if isinstance(x, dict) and x.get("字")]
    if ty:
        items.append("体用：" + "；".join(
            f"{x['字']}{('（' + x['十神'] + '）') if x.get('十神') else ''}为{x.get('体用', '')}" for x in ty))
    m = card.get("主功") or {}
    if isinstance(m, dict) and (_side(m, "主动方", "捕神") or m.get("依据")):
        t = f"主功：{gong(m)}"
        if m.get("依据"):
            t += f"\n   {m['依据']}"
        items.append(t)
        zz = card.get("日主坐支") or {}
        if is_hecai(m) and isinstance(zz, dict) and zz.get("坐支"):
            ok = {True: "得旺", False: "不旺"}.get(zz.get("得旺"), "")
            items.append(f"日主坐支：{zz['坐支']}{('，' + ok) if ok else ''}" + (f"。{zz['依据']}" if zz.get("依据") else ""))
    cands = [c for c in (card.get("候选功") or []) if isinstance(c, dict) and (_side(c, "主动方", "捕神") or c.get("依据"))]
    if cands:
        sub = []
        for c in cands:
            line = f"   - {gong(c)}"
            if c.get("依据"):
                line += f"：{c['依据']}"
            if c.get("若按它断"):
                line += f"\n     若按它断：{c['若按它断']}"
            sub.append(line)
        items.append("候选功：\n" + "\n".join(sub))
    else:
        items.append("候选功：没有，主功只有这一个读法")
    fs = [str(x) for x in (card.get("废神") or []) if str(x).strip()]
    if fs:
        items.append("废神：" + "、".join(fs))
    if card.get("净度"):
        items.append(f"净度：{card['净度']}")
    return "【结构】\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))


def parse_card(text: str) -> dict | None:
    """从模型输出里取 JSON（容忍前后多出来的字和代码块标记）"""
    t = str(text or "").strip()
    t = t.replace("```json", "").replace("```", "")
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        data = json.loads(t[a: b + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("主功"), dict):
        return None
    return data


def split_followup(text: str) -> tuple[str, dict]:
    """追问回答拆成正文和档案更新"""
    t = str(text or "")
    if ARCHIVE_MARK not in t:
        return t.strip(), {}
    body, _, tail = t.partition(ARCHIVE_MARK)
    tail = tail.replace("```json", "").replace("```", "")
    a, b = tail.find("{"), tail.rfind("}")
    upd = {}
    if a >= 0 and b > a:
        try:
            upd = json.loads(tail[a: b + 1])
        except json.JSONDecodeError:
            upd = {}
    return body.strip(), upd if isinstance(upd, dict) else {}
