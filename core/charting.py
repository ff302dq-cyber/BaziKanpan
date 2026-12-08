"""调用 scripts/ 里的排盘脚本，拼出这张盘的全部事实。

脚本全部纯 Python、零依赖，用子进程跑，和 AstrBot 主进程隔离。
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .parse import BRANCHES, STEMS, ChartRequest, find_clock_time, question_years

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
FACT_SCRIPT = {"盲派": "paipan_facts.py", "子平": "ziping_facts.py"}


class ChartError(Exception):
    """用户输入能看懂，但这张盘排不出来（说明会直接发给群友）"""


@dataclass
class ChartBundle:
    school: str
    pillars: list[str]
    gender: str
    birth_year: int | None = None
    qiyun: int | None = None
    source_lines: list[str] = field(default_factory=list)   # 盘从哪来、怎么推的
    warnings: list[str] = field(default_factory=list)       # 时辰边界、反推多解之类
    liunian: list[int] = field(default_factory=list)
    current_dayun: str = ""
    year_dayun: list[str] = field(default_factory=list)     # 每个关心流年落在哪步大运
    facts: str = ""
    question: str = ""
    shi_doubt: bool = False                                  # 时柱存疑：依赖时柱的断语写成条件式
    tail_notes: list[str] = field(default_factory=list)     # 代码追加在输出末尾的提醒
    birth_place: str = ""                                    # 出生地（存校准档用）
    clock_time: str = ""                                     # 钟表时间（存校准档用）
    birth_date: str = ""                                     # 公历日期（给出了或反推出来的）


async def _run(args: list[str], timeout: float = 40.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", *args,
        cwd=str(SCRIPTS),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise ChartError("排盘脚本超时了，稍后再试一次。")
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _tidy(text: str) -> str:
    return str(text).replace("\u300c", "“").replace("\u300d", "”").replace("\u00b7", "-")


def _gz_index(gz: str) -> int:
    s, b = STEMS.index(gz[0]), BRANCHES.index(gz[1])
    return next(i for i in range(60) if i % 10 == s and i % 12 == b)


def _gz(i: int) -> str:
    return STEMS[i % 10] + BRANCHES[i % 12]


def _stem_mismatch(pillars: list[str]) -> str:
    """五虎遁、五鼠遁核对：月干由年干定，时干由日干定"""
    ys, ms, mb = STEMS.index(pillars[0][0]), STEMS.index(pillars[1][0]), BRANCHES.index(pillars[1][1])
    # 寅月起：甲己丙寅、乙庚戊寅、丙辛庚寅、丁壬壬寅、戊癸甲寅
    expect_m = ((ys % 5) * 2 + 2 + (mb - 2) % 12) % 10
    if ms != expect_m:
        return f"月柱{pillars[1]}和年干{pillars[0][0]}对不上（按五虎遁该是{STEMS[expect_m]}{pillars[1][1]}）"
    ds, hs, hb = STEMS.index(pillars[2][0]), STEMS.index(pillars[3][0]), BRANCHES.index(pillars[3][1])
    expect_h = ((ds % 5) * 2 + hb) % 10
    if hs != expect_h:
        return f"时柱{pillars[3]}和日干{pillars[2][0]}对不上（按五鼠遁该是{STEMS[expect_h]}{pillars[3][1]}）"
    return ""


# 十二长生：火土同宫，阳顺阴逆（戊同丙长生寅，己同丁长生酉）
CS_STAGES = ["长生", "沐浴", "冠带", "临官", "帝旺", "衰", "病", "死", "墓", "绝", "胎", "养"]
CS_START = dict(zip(STEMS, "亥午寅酉寅酉巳子申卯"))


def cs_stage(stem: str, branch: str) -> str:
    start, b = BRANCHES.index(CS_START[stem]), BRANCHES.index(branch)
    yang = STEMS.index(stem) % 2 == 0
    return CS_STAGES[(b - start) % 12 if yang else (start - b) % 12]


def dayun_gz(pillars: list[str], gender: str, birth_year: int, qiyun: int, year: int) -> str:
    age = year - birth_year
    if age < qiyun:
        return ""
    yang = STEMS.index(pillars[0][0]) % 2 == 0
    forward = (yang and gender == "男") or (not yang and gender == "女")
    step = (age - qiyun) // 10 + 1
    mi = _gz_index(pillars[1])
    return _gz(mi + step if forward else mi - step)


def changsheng_table(pillars: list[str], extra: list[tuple[str, str]], extra_stems: list[str] = ()) -> str:
    """盘里每个天干（再加大运流年的天干）在四柱地支和大运流年地支上的十二长生"""
    stems = list(dict.fromkeys([p[0] for p in pillars] + list(extra_stems)))
    cols = [(f"{pos}支{p[1]}", p[1]) for pos, p in zip("年月日时", pillars)] + extra
    lines = [
        "## 补充：十二长生速查（代码算的，以此为准）",
        "",
        "口径：火土同宫、阳顺阴逆。戊同丙（长生寅、禄巳、刃午、墓戌），己同丁（长生酉、禄午、墓丑）。",
        "事实包里如果另有同生同死的一行，只作参考，主口径按这张表。表里没有的组合不要自己推。",
        "",
        "| 天干 | " + " | ".join(c[0] for c in cols) + " |",
        "|---|" + "---|" * len(cols),
    ]
    for s in stems:
        tag = "日主" if s == pillars[2][0] else ("" if any(s == p[0] for p in pillars) else "（运岁）")
        lines.append(f"| {s}{tag} | " + " | ".join(cs_stage(s, c[1]) for c in cols) + " |")
    return "\n".join(lines)


def current_dayun(pillars: list[str], gender: str, birth_year: int, qiyun: int, year: int) -> str:
    """按“年份差”口径找某一年所在的大运"""
    age = year - birth_year
    yang = STEMS.index(pillars[0][0]) % 2 == 0
    forward = (yang and gender == "男") or (not yang and gender == "女")
    if age < qiyun:
        return f"{year}年{age}岁，还没起运（{qiyun}岁起运）"
    step = (age - qiyun) // 10 + 1
    mi = _gz_index(pillars[1])
    gz = _gz(mi + step if forward else mi - step)
    start = birth_year + qiyun + (step - 1) * 10
    return f"{year}年{age}岁，行第{step}步大运{gz}（{start}–{start + 9}）"


async def _json(args: list[str]) -> dict:
    code, out, _ = await _run(args)
    try:
        return json.loads(out) if code == 0 else {}
    except json.JSONDecodeError:
        return {}


async def _find_place(text: str, hint: str = "") -> dict:
    """从群友的话里找出生地；找不到再用校准档里存过的"""
    if text:
        hit = await _json(["bzhelper.py", "findcity", "--text", text])
        if hit.get("ok"):
            return hit
    if hint:
        hit = await _json(["bzhelper.py", "city", "--name", hint])
        if hit.get("ok") and hit.get("hits"):
            q, lon = hit["hits"][0]
            return {"ok": True, "name": hint, "qualified": q, "lon": lon}
        hit = await _json(["bzhelper.py", "findcity", "--text", f"{hint}人"])
        if hit.get("ok"):
            return hit
    return {}


async def _check_hour(b: ChartBundle, date: str, clock: str, place: dict, from_pillars: bool) -> None:
    """核对时柱：真太阳时换了时辰、离时辰交界不到 30 分钟都标存疑；远离东经 120 度的提醒一句"""
    lon = place.get("lon") if place else None
    if lon is None:
        return
    b.birth_place = b.birth_place or place.get("name", "")
    if date and clock:
        r = await _json(["bzhelper.py", "solar", "--date", date, "--time", clock, "--lon", str(lon)])
        if r.get("ok"):
            if from_pillars:
                b.source_lines.append(f"按{place['name']}、钟表 {clock} 核对时柱：真太阳时约 {r['solar']}，{r['branch']}时")
                if r["branch"] != b.pillars[3][1]:
                    b.shi_doubt = True
                    b.warnings.append(f"真太阳时落在{r['branch']}时，和给的时柱{b.pillars[3]}对不上（也可能排盘 App 已经校正过），时柱存疑")
            if r["edge_minutes"] < 30:
                b.shi_doubt = True
                b.warnings.append(f"真太阳时 {r['solar']} 离时辰交界只差 {r['edge_minutes']} 分钟，时柱存疑")
    if abs(lon - 120) >= 22.5 and not (date and clock and not from_pillars):
        hours = abs(lon - 120) / 15
        b.tail_notes.append(
            f"提醒一句：出生地{place['name']}离东经 120 度远，北京时间和当地太阳时差了将近 {hours:.0f} 个小时，"
            "按北京时间排的时柱可能差出一个多时辰。排盘时没按出生地校正过的话，时柱要再核一下。"
        )
    elif abs(lon - 120) >= 22.5:
        b.tail_notes.append(
            f"提醒一句：出生地{place['name']}离东经 120 度远，北京时间和当地太阳时差出一个多时辰，"
            "这张盘已经按出生地换成真太阳时排了；要是拿别的 App 按北京时间排，时柱会对不上。"
        )


async def _solar_to_pillars(req: ChartRequest, b: ChartBundle, place_hint: str = "") -> None:
    city = ""
    if req.city_candidate:
        code, out, _ = await _run(["bzhelper.py", "city", "--name", req.city_candidate])
        try:
            if code == 0 and json.loads(out).get("ok"):
                city = req.city_candidate
        except json.JSONDecodeError:
            pass
    if not city:
        place = await _find_place(b.question, place_hint)
        if place:
            city = place["qualified"] if "/" in place.get("qualified", "") else place["name"]
    if city and b.question.startswith(city):
        b.question = b.question[len(city):].strip()
    args = ["paipan.py", "--date", req.date, "--time", req.time,
            "--gender", "male" if req.gender == "男" else "female", "--format", "json"]
    if city:
        args += ["--city", city]
    code, out, err = await _run(args)
    if code != 0:
        msg = (err or out).strip().splitlines()
        raise ChartError("排盘没排出来：" + (msg[-1] if msg else "未知原因"))
    data = json.loads(out)
    b.pillars = [data["四柱"][k]["干支"] for k in ("year", "month", "day", "hour")]
    b.birth_year = int(req.date[:4])
    runs = (data.get("大运") or {}).get("运程") or []
    if runs:
        b.qiyun = int(runs[0]["起"])
    solar = data.get("真太阳时") or {}
    line = f"公历 {req.date} {req.time}"
    if city:
        line += f"，{city}，真太阳时 {str(solar.get('真太阳时', ''))[-8:-3]}"
    else:
        line += "，没给出生地（或城市表里查不到），按钟表时间排，未做真太阳时校正"
        b.warnings.append("没做真太阳时校正：出生时间离时辰交界近的话，时柱可能有出入")
    b.source_lines.append(line)
    b.birth_date, b.clock_time = req.date, req.time
    if city:
        b.birth_place = city.split("/")[-1]
        cond = data.get("排盘条件") or {}
        if cond.get("经度") is not None:
            await _check_hour(b, req.date, req.time, {"name": b.birth_place, "lon": float(cond["经度"])}, False)
    qy = (data.get("大运") or {}).get("起运年龄")
    if qy:
        b.source_lines.append(f"起运：{qy}（{(data.get('大运') or {}).get('方向', '')}）")
    for w in data.get("告警") or []:
        text = w.get("说明") or w.get("message") or json.dumps(w, ensure_ascii=False) if isinstance(w, dict) else str(w)
        b.warnings.append(str(text))


async def _fill_birth_from_pillars(req: ChartRequest, b: ChartBundle, now_year: int) -> None:
    if req.birth_year and req.qiyun is not None:
        b.birth_year, b.qiyun = req.birth_year, req.qiyun
        b.source_lines.append(f"出生年 {b.birth_year}、{b.qiyun} 岁起运")
        return
    bad = _stem_mismatch(b.pillars)
    if bad:
        raise ChartError(bad + "。四柱可能抄错了，核对一下再发。")
    cands: list[dict] = []
    years = [req.birth_year - 1, req.birth_year] if req.birth_year else [None]
    for y in years:
        args = ["bzhelper.py", "reverse", "--pillars", " ".join(b.pillars),
                "--gender", b.gender, "--now", str(now_year)]
        if y:
            args += ["--year", str(y)]
        code, out, _ = await _run(args)
        if code == 0:
            cands += json.loads(out).get("candidates", [])
    if req.birth_year:
        cands = [c for c in cands if c["birth_year"] == req.birth_year]
    if not cands:
        if req.birth_year:
            b.warnings.append(f"群友给的出生年 {req.birth_year} 和这四柱对不上，大运年份没法换算")
        else:
            b.warnings.append("这组四柱在近一百二十年里找不到对应日期，大运年份没法换算")
        return
    # 年柱六十年一轮：优先挑现在 12～85 岁里最年轻的那个
    plausible = [c for c in cands if 12 <= now_year - c["birth_year"] <= 85]
    pick = min(plausible or cands, key=lambda c: now_year - c["birth_year"] if now_year >= c["birth_year"] else 999)
    b.birth_year = pick["birth_year"]
    b.qiyun = req.qiyun if req.qiyun is not None else pick["qiyun"]
    others = sorted({c["birth_year"] for c in cands} - {pick["birth_year"]})
    line = f"按四柱反推约生于 {pick['date'][:7]}"
    if req.qiyun is None:
        line += f"，{pick['qiyun_text']}起运（{pick['direction']}，时辰内误差几天）"
    b.source_lines.append(line)
    b.birth_date = pick["date"]
    if others and not req.birth_year:
        b.warnings.append(
            f"年柱六十年一轮，出生年按 {b.birth_year} 算；如果其实是 {'/'.join(map(str, others))} 年生，大运年份要整体平移"
        )


async def build_bundle(req: ChartRequest, school: str, now_year: int, now_month: int,
                       archive: dict | None = None) -> ChartBundle:
    """archive：这位群友这张盘的校准档，出生地和钟表时间这次没写就用档里的"""
    archive = archive or {}
    b = ChartBundle(school=school, pillars=list(req.pillars), gender=req.gender, question=req.question)
    if req.fixes:
        b.source_lines.append("形近字已按地支纠正：" + "、".join(req.fixes))
    if req.mode == "solar":
        await _solar_to_pillars(req, b, str(archive.get("出生地", "") or ""))
    else:
        await _fill_birth_from_pillars(req, b, now_year)
        # 默认按给的四柱断，不追问；群友（或校准档）给了出生地和钟表时间才核对时柱
        place = await _find_place(b.question, str(archive.get("出生地", "") or ""))
        clock = find_clock_time(b.question) or str(archive.get("钟表时间", "") or "")
        b.clock_time = clock
        if place:
            await _check_hour(b, b.birth_date, clock, place, True)

    years = [now_year] + ([now_year + 1] if now_month >= 10 else [])
    for y in question_years(b.question, b.birth_year):
        if y not in years:
            years.append(y)
    if re.search(r"明年", b.question) and now_year + 1 not in years:
        years.append(now_year + 1)
    b.liunian = years

    args = [FACT_SCRIPT[school], "--pillars", " ".join(b.pillars), "--gender", b.gender]
    if b.birth_year:
        args += ["--birth-year", str(b.birth_year)]
    if b.qiyun is not None:
        args += ["--qiyun", str(b.qiyun)]
    for y in years:
        args += ["--liunian", str(y)]
    if school == "盲派" and re.search(r"几月|哪个月|哪月|月份|每个月|逐月", b.question):
        qy = question_years(b.question, b.birth_year)
        target = qy[0] if qy else (now_year + 1 if "明年" in b.question else now_year)
        args += ["--liuyue", str(target)]
    code, out, err = await _run(args)
    if code != 0 or not out.strip():
        msg = (err or out).strip().splitlines()
        raise ChartError("事实包没算出来：" + (msg[-1] if msg else "未知原因"))
    extra, extra_stems = [], []
    if b.birth_year and b.qiyun is not None:
        seen = set()
        for y in years:
            gz = dayun_gz(b.pillars, b.gender, b.birth_year, b.qiyun, y)
            if gz and gz not in seen:
                seen.add(gz)
                extra.append((f"运{gz}", gz[1]))
                extra_stems.append(gz[0])
    for y in years:
        gz = _gz((y - 4) % 60)
        extra.append((f"{y}年{gz}", gz[1]))
        extra_stems.append(gz[0])
    b.facts = out.strip() + "\n\n" + changsheng_table(b.pillars, extra, extra_stems)
    # 盘头要发给群友：万一脚本和引擎里还有直角引号、中间点，换成中文双引号和短横线
    b.warnings = [_tidy(w) for w in b.warnings]
    b.source_lines = [_tidy(x) for x in b.source_lines]
    if b.birth_year and b.qiyun is not None:
        b.current_dayun = current_dayun(b.pillars, b.gender, b.birth_year, b.qiyun, now_year)
        b.year_dayun = [current_dayun(b.pillars, b.gender, b.birth_year, b.qiyun, y) for y in years if y != now_year]
    return b
