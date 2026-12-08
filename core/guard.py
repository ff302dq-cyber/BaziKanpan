"""盲派输出的兜底检查：子平口径的词、道歉认错的话、另说关系跑出存疑栏，代码扫一遍。

只管盲派（庚）的主断和追问。子平对照指令和己的输出不扫。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 盲派主断里一律不许出现的子平口径
ZIPING_TERMS = ("喜用", "喜神", "忌神", "用神", "身强", "身弱", "扶抑", "调候", "护身", "平衡",
                "财来破印", "贪财坏印", "伤官见官")
# 群友补充情况后直接更正，不道歉、不说认错的话
APOLOGY_TERMS = ("我认", "判偏了", "判偏", "抱歉", "对不起", "不好意思", "我错了", "是我看错")
DOUBT_SECTION = "存疑"

# 打分计分的说法：计5分、得 3 分、5比4（几分钟不算）
SCORE_RE = re.compile(r"(?:计|得|共|合计|记)\s*\d+(?:\.\d+)?\s*分(?!钟)|\d+\s*分\s*(?:对|比|vs)\s*\d+|\d+\s*比\s*\d+")
SECTION_RE = re.compile(r"^\s*【([^】]{1,8})】", re.M)


@dataclass
class Hit:
    section: int        # 第几段（split_sections 之后的下标）
    term: str
    why: str


def lingshuo_patterns(facts: str) -> list[tuple[re.Pattern, str]]:
    """从事实包的另说关系里取出地支对（如子巳），生成匹配“子巳暗合”“巳子绝”“水绝于巳”这类说法的正则"""
    pats, seen = [], set()
    for line in facts.splitlines():
        if "另说" not in line and "段派主断不认" not in line and "段派不认" not in line:
            continue
        for a, b in re.findall(r"([子丑寅卯辰巳午未申酉戌亥])[-\u00b7 ]?[^\s　]{0,4}?([子丑寅卯辰巳午未申酉戌亥])", line):
            key = frozenset(a + b)
            if len(key) < 2 or key in seen:
                continue
            seen.add(key)
            pair = f"[{a}{b}][{a}{b}]"
            pats.append((re.compile(rf"{pair}(?:暗合|相合|之合|合|绝|相绝)"), f"{a}{b}的另说关系"))
        m = re.search(r"(.)绝于(.)", line)
        if m:
            pats.append((re.compile(rf"{m.group(1)}绝于{m.group(2)}"), f"{m.group(1)}绝于{m.group(2)}（另说）"))
    return pats


def _sections(text: str) -> list[str]:
    starts = [m.start() for m in SECTION_RE.finditer(text)]
    if not starts:
        return [text]
    parts = [text[: starts[0]]] if text[: starts[0]].strip() else []
    for a, b in zip(starts, starts[1:] + [len(text)]):
        parts.append(text[a:b])
    return parts


def scan(text: str, facts: str = "", apology: bool = False, extra: tuple = ()) -> list[Hit]:
    """扫一遍，返回命中项。apology=True 时连道歉认错的话一起扫（追问用）；extra 是 (词, 原因) 的额外禁词"""
    hits: list[Hit] = []
    terms = ZIPING_TERMS + (APOLOGY_TERMS if apology else ())
    lpats = lingshuo_patterns(facts) if facts else []
    for i, sec in enumerate(_sections(text)):
        for t in terms:
            if t in sec:
                why = "子平口径" if t in ZIPING_TERMS else "道歉认错的话"
                hits.append(Hit(i, t, why))
        mm = SCORE_RE.search(sec)
        if mm:
            hits.append(Hit(i, mm.group(0), "打分计分的说法，只写推演和结论"))
        for t, why in extra:
            if t in sec:
                hits.append(Hit(i, t, why))
        m = SECTION_RE.match(sec)
        if m and DOUBT_SECTION in m.group(1):
            continue
        for pat, name in lpats:
            mm = pat.search(sec)
            if mm:
                hits.append(Hit(i, mm.group(0), f"{name}只能放在存疑栏"))
    return hits


def scan_scores(text: str) -> list[Hit]:
    """子平（己、子平对照）只扫打分计分的说法"""
    hits = []
    for i, sec in enumerate(_sections(text)):
        mm = SCORE_RE.search(sec)
        if mm:
            hits.append(Hit(i, mm.group(0), "打分计分的说法，只写推理和结论"))
    return hits


def describe(hits: list[Hit]) -> str:
    seen, out = set(), []
    for h in hits:
        k = (h.term, h.why)
        if k not in seen:
            seen.add(k)
            out.append(f"“{h.term}”（{h.why}）")
    return "、".join(out)


def strip_sentences(text: str, hits: list[Hit]) -> str:
    """最后的保险：改写过还命中，就把含这个词的那一句删掉"""
    for h in hits:
        text = re.sub(rf"[^。！？\n]*{re.escape(h.term)}[^。！？\n]*[。！？]?", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def rule_text() -> str:
    listed = "、".join(ZIPING_TERMS)
    return (
        "【盲派禁词】\n"
        "不要打分、计分，不写几分对几分。\n"
        f"盲派主断里一律不许出现这些子平口径的词：{listed}。"
        "也不许用它们的意思换个说法：不按喜忌、强弱、平衡断吉凶，不说印护身、财来破印、伤官见官为祸。"
        "吉凶只看这个字、这一年对主功是加功还是破功，或者只动了某个体用字。"
    )
