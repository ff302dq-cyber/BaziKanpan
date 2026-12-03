#!/usr/bin/env python3
"""插件用的小工具（输出 JSON）。

  city    --name 北京                 城市表里查不查得到
  reverse --pillars "辛巳 庚寅 戊申 戊午" --gender 女 --now 2026 [--year 2001]
          由四柱反推公历出生日期，顺带算起运岁数。
          年柱六十年一轮，所以会给出多个候选，插件按年龄合理性挑一个。

排盘引擎是 engine/bazi（bazi-fortune，MIT），这里只调用、不改动。
"""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "engine"))

from bazi.chart import BirthInput, build_chart, _day_pillar_index  # noqa: E402
from bazi.cities import lookup_city  # noqa: E402
from bazi.dayun import compute_dayun  # noqa: E402

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"


def gz_index(gz: str) -> int:
    s, b = STEMS.index(gz[0]), BRANCHES.index(gz[1])
    for i in range(60):
        if i % 10 == s and i % 12 == b:
            return i
    raise ValueError(f"不合法的干支：{gz}")


def hour_for_branch(b: int) -> tuple[int, int]:
    # 子时取 0:30（避开晚子时口径），其余取时辰正中
    return (0, 30) if b == 0 else (2 * b, 0)


def reverse(pillars: list[str], gender: str, now: int, only_year: int | None):
    yi, mi, di, hi = (gz_index(p) for p in pillars)
    g = {"男": "male", "女": "female"}[gender]
    hh, mm = hour_for_branch(hi % 12)
    years = [only_year] if only_year else range(now - 120, now + 1)
    found = []
    for y in years:
        if (y - 4) % 60 != yi:
            continue
        d = date(y, 1, 20)
        end = date(y + 1, 2, 20)
        while d <= end:
            if _day_pillar_index(d.year, d.month, d.day) == di:
                try:
                    chart = build_chart(BirthInput(year=d.year, month=d.month, day=d.day,
                                                   hour=hh, minute=mm, gender=g))
                except ValueError:
                    chart = None
                if chart and [chart.pillars[k].ganzhi for k in ("year", "month", "day", "hour")] == pillars:
                    info, dy = compute_dayun(chart, 8)
                    found.append({
                        "date": d.isoformat(),
                        "time": f"{hh:02d}:{mm:02d}",
                        "birth_year": d.year,
                        "qiyun": dy[0].start_age,
                        "qiyun_text": f"{info.years}年{info.months}个月{info.days}天",
                        "direction": info.direction,
                    })
                d += timedelta(days=60)
            else:
                d += timedelta(days=1)
    return found


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("city")
    c.add_argument("--name", required=True)
    r = sub.add_parser("reverse")
    r.add_argument("--pillars", required=True)
    r.add_argument("--gender", required=True, choices=["男", "女"])
    r.add_argument("--now", type=int, required=True)
    r.add_argument("--year", type=int)
    a = ap.parse_args()
    if a.cmd == "city":
        hits = lookup_city(a.name)
        print(json.dumps({"ok": bool(hits), "hits": [[str(q), lon] for q, lon in hits[:3]]}, ensure_ascii=False))
        return 0
    pillars = a.pillars.split()
    print(json.dumps({"ok": True, "candidates": reverse(pillars, a.gender, a.now, a.year)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
