from __future__ import annotations

import asyncio
import json
import re
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register

from ._ledger_shim import billed_text_chat
from .core.charting import ChartBundle, ChartError, build_bundle
from .core.forward import send_plain_text, send_reading_forward
from .core.identity import (
    display_name,
    explicitly_mentions_bot,
    get_wake_prefixes,
    has_explicit_wake_prefix,
    reply_message_id,
    source_key,
)
from .core.llm import Insufficient, ModelError, run_chat
from .core.parse import detect_category, parse_request
from .core.prompt import (
    TONE,
    banned_words_rule,
    build_followup_prompt,
    build_reading_prompt,
    build_system,
    split_answer,
    split_archive,
)
from .core.render import split_long, tidy_block, to_nodes
from .core.search import WebSearcher

PLUGIN_NAME = "astrbot_plugin_bazi_kanpan"
VERSION = "2.0.0"
SHANGHAI = ZoneInfo("Asia/Shanghai")
CMD = {"盲派": "mp", "子平": "zp"}
COMPARE_CMD = "dz"
CMD_RE = re.compile(r"^\s*/?\s*(mp|zp|dz)(?:\s+|$)([\s\S]*)$", re.I)
WEEKDAYS = "一二三四五六日"

HELP = """用法（{cmd} 后面跟盘，再跟想说的话，可以不写）：
- 四柱：/{cmd} 辛巳 庚寅 戊申 戊午 女 看看事业
- 公历生日：/{cmd} 2001-02-14 13:20 女 北京 今年感情怎么样
盘后面想写什么都行：盘主的职业、在读还是上班、经历、哪年结过婚换过工作、现在走什么运、出生地和几点出生，再加上想问的事，问得越具体答得越细。
只给四柱也行，出生年和起运岁数会按四柱反推；想写准一点可以加“2001年生 起运6”。
公历生日记得带出生城市，用来校正真太阳时。
看完以后引用那份分析{at}继续追问。"""

HELP_DZ = """子平对照（和盲派主断分开发）：
- /dz 辛巳 庚寅 戊申 戊午 女 看看事业
- 引用庚之前的那份盲派分析{at}发 /dz，直接用那张盘
- 之前看过盘的，直接发 /dz 就用你最近那张盘"""


@register(
    PLUGIN_NAME,
    "菌菌",
    "八字看盘：庚盲派、己子平。盲派和子平各一份看盘提示词，模型自由分段，知识库、事实包、校准档可开关，可联网搜索",
    VERSION,
    "https://github.com/ff302dq-cyber/BaziKanpan",
)
class BaziKanpanPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.store = None
        self._seen: OrderedDict[str, float] = OrderedDict()

    async def initialize(self):
        from .core.store import ReadingStore

        try:
            from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

            data_dir = Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME
        except Exception:  # noqa: BLE001
            data_dir = Path(StarTools.get_data_dir()) / PLUGIN_NAME
        self.store = ReadingStore(data_dir / "readings.sqlite3")
        logger.info(f"[Bazi] 已加载，流派={self._school()}，指令=/{CMD[self._school()]}")

    async def terminate(self):
        if self.store:
            self.store.close()

    # ---------- 配置 ----------
    def _school(self) -> str:
        v = str(self.config.get("school", "盲派") or "盲派")
        return v if v in CMD else "盲派"

    def _node_name(self) -> str:
        default = "庚" if self._school() == "盲派" else "己"
        return str(self.config.get("forward_node_name", "") or default).strip() or default

    def _flag(self, key: str, default: bool = True) -> bool:
        return bool(self.config.get(key, default))

    def _int(self, key: str, default: int) -> int:
        try:
            return int(self.config.get(key, default))
        except (TypeError, ValueError):
            return default

    def _banned(self) -> list[str] | None:
        v = self.config.get("banned_words", None)
        return None if v is None else [str(x).strip() for x in v if str(x).strip()]

    def _kanpan_prompt(self, school: str) -> str:
        """盲派和子平各用各的提示词：庚的 /dz 子平对照也用子平那份"""
        key = "kanpan_prompt_mp" if school == "盲派" else "kanpan_prompt_zp"
        return str(self.config.get(key, "") or "")

    def _tone(self, school: str) -> str:
        return str(self.config.get("tone", "") or "").strip() or TONE[school]

    def _first_time(self, key: str) -> bool:
        now = time.time()
        while self._seen and next(iter(self._seen.values())) < now - 600:
            self._seen.popitem(last=False)
        if key in self._seen:
            return False
        self._seen[key] = now
        return True

    # ---------- 模型 ----------
    async def _persona(self, event: AstrMessageEvent) -> str:
        if not self._flag("use_persona", True):
            return ""
        try:
            p = await self.context.persona_manager.get_default_persona_v3(umo=event.unified_msg_origin)
            return str(p.get("prompt", "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    async def _provider(self, event: AstrMessageEvent):
        pid = str(self.config.get("provider_id", "") or "").strip()
        if not pid:
            pid = str(await self.context.get_current_chat_provider_id(umo=event.unified_msg_origin) or "")
        provider = self.context.get_provider_by_id(pid) if pid else None
        if provider is None or not hasattr(provider, "text_chat"):
            raise ModelError("没有可用的模型，请在插件配置里选一个")
        return provider

    def _date_line(self) -> str:
        if not self._flag("append_date", True):
            return ""
        now = datetime.now(SHANGHAI)
        return f"当前日期：{now.year}年{now.month}月{now.day}日 星期{WEEKDAYS[now.weekday()]}（北京时间）"

    async def _system(self, event: AstrMessageEvent, school: str, tone: str | None = None) -> str:
        return build_system(
            await self._persona(event),
            self._kanpan_prompt(school),
            tone if tone is not None else self._tone(school),
            banned_words_rule(self._banned()),
            self._date_line(),
        )

    def _searcher(self, event: AstrMessageEvent) -> WebSearcher | None:
        if not self._flag("search_enabled", True):
            return None
        searcher = WebSearcher(self.context, str(self.config.get("tavily_key", "") or ""))
        if not searcher.source(event):
            logger.warning("[Bazi] 联网搜索已开启，但插件没填 Tavily key，AstrBot 自带网页搜索也没配 key，本次不提供搜索")
            return None
        return searcher

    async def _generate(self, event: AstrMessageEvent, system: str, prompt: str) -> str | None:
        """返回模型的回答；出错时已经回过群友，返回 None"""
        try:
            provider = await self._provider(event)
        except ModelError as exc:
            await send_plain_text(event, f"这次没看出来：{exc}")
            return None
        every = self._flag("bill_every_call", False)

        async def chat(kwargs: dict, step: int):
            if step == 0 or every:
                return await billed_text_chat(provider, event, "bazi", **kwargs)
            return await provider.text_chat(**kwargs)

        timeout = max(self._int("timeout", 300), 10)
        try:
            return await asyncio.wait_for(
                run_chat(chat=chat, event=event, system_prompt=system, prompt=prompt,
                         searcher=self._searcher(event), max_tool_rounds=self._int("max_tool_rounds", 5)),
                timeout=timeout,
            )
        except Insufficient:
            return None  # 话费不足：账本那边已经提醒过了
        except asyncio.TimeoutError:
            await send_plain_text(event, f"这次没看出来：{timeout} 秒内没等到模型回答，稍后再试。")
        except ModelError as exc:
            await send_plain_text(event, f"这次没看出来：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 模型调用失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, f"这次没看出来，模型那边出了问题：{type(exc).__name__}: {str(exc)[:150]}")
        return None

    def _answer_nodes(self, text: str, asked: bool) -> list[str]:
        """带问题时，问题回答单独成一个节点（太长才拆），后面的分析按模型自己的标题分节"""
        limit = max(self._int("node_max_chars", 3000), 200)
        if asked:
            ans, analysis = split_answer(text)
            if ans:
                return split_long(tidy_block(ans), limit) + to_nodes(analysis, limit)
        return to_nodes(text, limit)

    # ---------- 指令 ----------
    @filter.command("mp", priority=100)
    async def cmd_mp(self, event: AstrMessageEvent):
        """盲派看盘：/mp 四柱 性别 想说的话"""
        await self._handle(event, "盲派")

    @filter.command("zp", priority=100)
    async def cmd_zp(self, event: AstrMessageEvent):
        """子平看盘：/zp 四柱 性别 想说的话"""
        await self._handle(event, "子平")

    @filter.command("dz", priority=100)
    async def cmd_dz(self, event: AstrMessageEvent):
        """庚的子平对照：/dz 四柱 性别，结果和盲派主断分开发"""
        await self._handle_compare(event)

    def _args(self, event: AstrMessageEvent) -> str:
        text = str(event.message_str or "").strip()
        for p in sorted(get_wake_prefixes(self.context), key=len, reverse=True):
            if p and text.startswith(p):
                text = text[len(p):].lstrip()
                break
        m = CMD_RE.match(text)
        return (m.group(2) if m else text).strip()

    def _now(self, event: AstrMessageEvent) -> datetime:
        return datetime.fromtimestamp(int(getattr(event.message_obj, "timestamp", 0) or time.time()), tz=SHANGHAI)

    def _header(self, user_name: str, title: str, bundle: ChartBundle) -> list[str]:
        header = [f"【{user_name}】发来的盘 - {title}",
                  f"{'乾造' if bundle.gender == '男' else '坤造'}　{' '.join(bundle.pillars)}"]
        header += bundle.source_lines
        if bundle.current_dayun:
            header.append(bundle.current_dayun)
        if bundle.warnings:
            header.append("注意：" + "；".join(bundle.warnings))
        return header

    async def _send(self, event: AstrMessageEvent, texts: list[str], node: str) -> str | None:
        result = await send_reading_forward(event, texts, node)
        logger.info(f"[Bazi] 发送 status={result.status} msg_id={result.message_id} err={result.error}")
        if result.status == "failed":
            await send_plain_text(event, "\n\n".join(texts))
            return None
        return str(result.message_id) if result.message_id else None

    async def _handle(self, event: AstrMessageEvent, school: str):
        event.should_call_llm(True)  # 这个接口传 True 才是“禁止默认 LLM 请求”
        event.stop_event()
        if self._school() != school:
            return  # 这个指令归另一位，这边安静吞掉，免得被当成聊天去调模型
        key = source_key(event)
        if not self._first_time(key):
            return
        cmd = CMD[school]
        at = "并 @我 " if event.get_group_id() else ""
        req = parse_request(self._args(event))
        if req.error:
            msg = HELP.format(cmd=cmd, at=at) if req.error == "need_input" else req.error
            await send_plain_text(event, msg)
            return

        uid = str(event.get_sender_id())
        use_archive = self._flag("use_archive", True)
        pillars_key = " ".join(req.pillars) if req.mode == "pillars" else ""
        saved = self.store.archive(uid, pillars_key, req.gender) if (use_archive and pillars_key) else {}
        now = self._now(event)
        try:
            bundle = await build_bundle(req, school, now.year, now.month, saved)
        except ChartError as exc:
            await send_plain_text(event, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 排盘失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "排盘的时候出了岔子，稍后再试一次。")
            return

        pillars = " ".join(bundle.pillars)
        archive = None
        if use_archive:
            given = {}
            if bundle.birth_place:
                given["出生地"] = bundle.birth_place
            if bundle.clock_time:
                given["钟表时间"] = bundle.clock_time
            if req.mode == "solar":
                given["出生日期"] = req.date
            cat = detect_category(bundle.question)
            if cat:
                given["大类"] = cat
            archive = (self.store.merge_archive(uid, pillars, bundle.gender, given) if given
                       else self.store.archive(uid, pillars, bundle.gender))

        ack = str(self.config.get("ack_text", "") or "").strip()
        if ack:
            await send_plain_text(event, ack)

        user_name = await display_name(event)
        asked = bool(bundle.question.strip())
        prompt = build_reading_prompt(
            bundle, school, user_name, archive,
            use_facts=self._flag("use_facts", True), use_knowledge=self._flag("use_knowledge", True),
            want_archive=use_archive,
        )
        raw = await self._generate(event, await self._system(event, school), prompt)
        if raw is None:
            return
        answer, update = split_archive(raw)
        if use_archive and update:
            self.store.merge_archive(uid, pillars, bundle.gender, update)

        header = self._header(user_name, school, bundle)
        texts = (["\n".join(header)] if self._flag("show_header", True) else [])
        texts += self._answer_nodes(answer, asked) + bundle.tail_notes
        rid = self.store.add(
            user_id=uid, group_id=str(event.get_group_id() or ""),
            user_name=user_name, school=school, pillars=pillars, gender=bundle.gender,
            source="\n".join(header[2:]), facts=bundle.facts, question=bundle.question, answer=answer, card="",
        )
        mid = await self._send(event, texts, self._node_name())
        if mid:
            self.store.link_message(rid, mid)

    # ---------- 庚的子平对照 ----------
    async def _handle_compare(self, event: AstrMessageEvent):
        event.should_call_llm(True)
        event.stop_event()
        if self._school() != "盲派":
            return  # 己那边本来就是子平，不接这个指令
        key = source_key(event)
        if not self._first_time(key):
            return
        at = "并 @我 " if event.get_group_id() else ""
        uid = str(event.get_sender_id())
        args = self._args(event)
        req = parse_request(args)
        if req.error == "need_input" or not args:
            # 不带盘：先看是不是引用了庚的分析，再找这个人最近的档
            record = self.store.by_message(reply_message_id(event)) if reply_message_id(event) else None
            pillars, gender = "", ""
            if record:
                pillars, gender = record["pillars"], record["gender"]
            else:
                latest = self.store.latest_archive(uid)
                pillars, gender = latest.get("四柱", ""), latest.get("性别", "")
            if not pillars:
                await send_plain_text(event, HELP_DZ.format(at=at))
                return
            req = parse_request(f"{pillars} {gender} {args}".strip())
        if req.error:
            await send_plain_text(event, req.error if req.error != "need_input" else HELP_DZ.format(at=at))
            return
        now = self._now(event)
        try:
            bundle = await build_bundle(req, "子平", now.year, now.month)
        except ChartError as exc:
            await send_plain_text(event, str(exc))
            return
        user_name = await display_name(event)
        prompt = build_reading_prompt(
            bundle, "子平", user_name, None,
            use_facts=self._flag("use_facts", True), use_knowledge=self._flag("use_knowledge", True),
            want_archive=False, compare=True,
        )
        raw = await self._generate(event, await self._system(event, "子平", tone=self._tone("盲派")), prompt)
        if raw is None:
            return
        answer, _ = split_archive(raw)
        header = self._header(user_name, "子平对照（另说，和盲派主断分开看）", bundle)
        texts = ["\n".join(header)] + self._answer_nodes(answer, bool(bundle.question.strip())) + bundle.tail_notes
        await self._send(event, texts, f"{self._node_name()} 子平对照")

    # ---------- 追问 ----------
    @filter.event_message_type(filter.EventMessageType.ALL, priority=100000)
    async def followup(self, event: AstrMessageEvent):
        if not self._flag("followup_enabled", True) or self.store is None:
            return
        rid_msg = reply_message_id(event)
        if not rid_msg:
            return
        record = self.store.by_message(rid_msg)
        if not record or record["school"] != self._school():
            return
        prefixes = get_wake_prefixes(self.context)
        if event.get_group_id() and not (explicitly_mentions_bot(event) or has_explicit_wake_prefix(event, prefixes)):
            return
        question = str(event.message_str or "").strip()
        for p in sorted(prefixes, key=len, reverse=True):
            if p and question.startswith(p):
                question = question[len(p):].strip()
                break
        if not question or CMD_RE.match(question):
            return

        event.should_call_llm(True)
        event.stop_event()
        key = source_key(event)
        if not self._first_time(key):
            return
        sender = str(event.get_sender_id())
        owner = record["user_id"]
        if self._flag("followup_same_user_only", False) and sender != owner:
            await send_plain_text(event, "这张盘只接受盘主本人追问。")
            return
        history = json.loads(record.get("history") or "[]")
        limit = self._int("followup_max_count", 5)
        if limit and len(history) >= limit:
            await send_plain_text(event, "这张盘能追问的次数用完了，想接着看就重新发一次盘。")
            return

        school = record["school"]
        is_owner = sender == owner
        use_archive = self._flag("use_archive", True)
        archive = None
        if use_archive:
            archive = self.store.archive(owner, record["pillars"], record["gender"])
            cat = detect_category(question) if is_owner else ""
            if cat:
                archive = self.store.merge_archive(owner, record["pillars"], record["gender"], {"大类": cat})
        user_name = await display_name(event)
        prompt = build_followup_prompt(
            record, history, question, user_name, archive,
            use_facts=self._flag("use_facts", True), use_knowledge=self._flag("use_knowledge", True),
            want_archive=use_archive and is_owner,
        )
        raw = await self._generate(event, await self._system(event, school), prompt)
        if raw is None:
            return
        body, update = split_archive(raw)
        if use_archive and is_owner and update:
            self.store.merge_archive(owner, record["pillars"], record["gender"], update)
        if not body:
            await send_plain_text(event, "这次追问没答上来，换个问法试试。")
            return
        nodes = to_nodes(body, max(self._int("node_max_chars", 3000), 200))
        if len(nodes) <= 1:
            await send_plain_text(event, nodes[0] if nodes else body)
        else:
            await self._send(event, nodes, self._node_name())
        self.store.append_history(record["id"], question, body)
