from __future__ import annotations

import re
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register

from ._ledger_shim import billed_generate
from .core.charting import ChartError, build_bundle
from .core.forward import send_plain_text, send_reading_forward
from .core.identity import (
    display_name,
    explicitly_mentions_bot,
    get_wake_prefixes,
    has_explicit_wake_prefix,
    reply_message_id,
    source_key,
)
from .core.parse import parse_request
from .core.prompt import build_followup_prompt, build_reading_prompt, split_sections
from .core.store import ReadingStore

PLUGIN_NAME = "astrbot_plugin_bazi_kanpan"
SHANGHAI = ZoneInfo("Asia/Shanghai")
CMD = {"盲派": "mp", "子平": "zp"}
CMD_RE = re.compile(r"^\s*/?\s*(mp|zp)(?:\s+|$)([\s\S]*)$", re.I)

HELP = """用法（{cmd} 后面跟盘，再跟想问的事，问题可以不写）：
- 四柱：/{cmd} 辛巳 庚寅 戊申 戊午 女 看看事业
- 公历生日：/{cmd} 2001-02-14 13:20 女 北京 今年感情怎么样
盘后面想写什么都行：盘主的职业、经历、哪年结过婚换过工作、现在走什么运，再加上想问的事，问得越具体拆得越细。
只给四柱也行，出生年和起运岁数会按四柱反推；想写准一点可以加【2001年生 起运6】。
公历生日记得带出生城市，用来校正真太阳时。
看完以后引用那份分析{at}继续追问。"""


@register(
    PLUGIN_NAME,
    "菌菌",
    "八字看盘：庚盲派做功、己子平格局，技能全文进提示词，代码算事实包",
    "1.0.6",
    "",
)
class BaziKanpanPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.store: ReadingStore | None = None
        self._seen: OrderedDict[str, float] = OrderedDict()

    async def initialize(self):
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

    def _banned(self) -> list[str] | None:
        v = self.config.get("banned_words", None)
        return None if v is None else [str(x).strip() for x in v if str(x).strip()]

    def _int(self, key: str, default: int) -> int:
        try:
            return int(self.config.get(key, default))
        except (TypeError, ValueError):
            return default

    def _first_time(self, key: str) -> bool:
        now = time.time()
        while self._seen and next(iter(self._seen.values())) < now - 600:
            self._seen.popitem(last=False)
        if key in self._seen:
            return False
        self._seen[key] = now
        return True

    # ---------- LLM ----------
    async def _persona(self, event: AstrMessageEvent) -> str:
        try:
            p = await self.context.persona_manager.get_default_persona_v3(umo=event.unified_msg_origin)
            return str(p.get("prompt", "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    async def _provider_id(self, event: AstrMessageEvent) -> str:
        pid = str(self.config.get("provider_id", "") or "").strip()
        if pid:
            try:
                if self.context.get_provider_by_id(pid):
                    return pid
            except Exception:  # noqa: BLE001
                pass
        pid = await self.context.get_current_chat_provider_id(umo=event.unified_msg_origin)
        if not pid:
            raise RuntimeError("没有可用的模型，请在插件配置里选一个")
        return str(pid)

    async def _llm(self, event: AstrMessageEvent, prompt: str) -> str | None:
        kwargs = {"chat_provider_id": await self._provider_id(event), "prompt": prompt}
        persona = await self._persona(event)
        if persona:
            kwargs["system_prompt"] = persona
        resp = await billed_generate(self.context, event, "bazi", **kwargs)
        if resp is None:  # 话费不足：账本那边已经提醒过了
            return None
        return str(getattr(resp, "completion_text", "") or "").strip()

    # ---------- 看盘 ----------
    @filter.command("mp", priority=100)
    async def cmd_mp(self, event: AstrMessageEvent):
        """盲派看盘：/mp 四柱 性别 问题"""
        await self._handle(event, "盲派")

    @filter.command("zp", priority=100)
    async def cmd_zp(self, event: AstrMessageEvent):
        """子平看盘：/zp 四柱 性别 问题"""
        await self._handle(event, "子平")

    def _args(self, event: AstrMessageEvent) -> str:
        text = str(event.message_str or "").strip()
        for p in sorted(get_wake_prefixes(self.context), key=len, reverse=True):
            if p and text.startswith(p):
                text = text[len(p):].lstrip()
                break
        m = CMD_RE.match(text)
        return (m.group(2) if m else text).strip()

    async def _handle(self, event: AstrMessageEvent, school: str):
        event.should_call_llm(False)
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

        now = datetime.fromtimestamp(int(getattr(event.message_obj, "timestamp", 0) or time.time()), tz=SHANGHAI)
        try:
            bundle = await build_bundle(req, school, now.year, now.month)
        except ChartError as exc:
            await send_plain_text(event, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 排盘失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "排盘的时候出了岔子，稍后再试一次。")
            return

        ack = str(self.config.get("ack_text", "") or "").strip()
        if ack:
            await send_plain_text(event, ack)

        user_name = await display_name(event)
        node = self._node_name()
        prompt = build_reading_prompt(
            bundle, user_name, node,
            self._int("question_max_chars", 3000) if bundle.question.strip() else self._int("max_chars", 1800),
            self._banned(),
            str(self.config.get("extra_instructions", "") or ""),
            str(self.config.get("tone", "") or ""),
        )
        try:
            answer = await self._llm(event, prompt)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 模型调用失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "这次没看出来，模型那边出了点问题，稍后再试。")
            return
        if answer is None:
            return
        if not answer:
            await send_plain_text(event, "这次没看出来，模型返回了空白，稍后再试。")
            return

        header = [f"{user_name} 的盘 - {school}",
                  f"{'乾造' if bundle.gender == '男' else '坤造'}　{' '.join(bundle.pillars)}"]
        header += bundle.source_lines
        if bundle.current_dayun:
            header.append(bundle.current_dayun)
        if bundle.warnings:
            header.append("注意：" + "；".join(bundle.warnings))
        texts = []
        if bool(self.config.get("show_header", True)):
            texts.append("\n".join(header))
        texts += split_sections(answer)

        rid = self.store.add(
            user_id=str(event.get_sender_id()), group_id=str(event.get_group_id() or ""),
            user_name=user_name, school=school, pillars=" ".join(bundle.pillars), gender=bundle.gender,
            source="\n".join(header[2:]), facts=bundle.facts, question=bundle.question, answer=answer,
        )
        result = await send_reading_forward(event, texts, node)
        logger.info(f"[Bazi] 发送 status={result.status} msg_id={result.message_id} err={result.error}")
        if result.status == "failed":
            await send_plain_text(event, "\n\n".join(texts))
        elif result.message_id:
            self.store.link_message(rid, str(result.message_id))

    # ---------- 追问 ----------
    @filter.event_message_type(filter.EventMessageType.ALL, priority=100000)
    async def followup(self, event: AstrMessageEvent):
        if not bool(self.config.get("followup_enabled", True)) or self.store is None:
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

        event.should_call_llm(False)
        event.stop_event()
        key = source_key(event)
        if not self._first_time(key):
            return
        if bool(self.config.get("followup_same_user_only", False)) and str(event.get_sender_id()) != record["user_id"]:
            await send_plain_text(event, "这张盘只接受盘主本人追问。")
            return
        import json

        history = json.loads(record.get("history") or "[]")
        limit = self._int("followup_max_count", 5)
        if limit and len(history) >= limit:
            await send_plain_text(event, "这张盘能追问的次数用完了，想接着看就重新发一次盘。")
            return
        prompt = build_followup_prompt(
            record, history, question, await display_name(event), self._node_name(),
            self._int("followup_max_chars", 600), self._banned(),
            str(self.config.get("extra_instructions", "") or ""),
            str(self.config.get("tone", "") or ""),
        )
        try:
            answer = await self._llm(event, prompt)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 追问失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "这次追问没答上来，稍后再试。")
            return
        if answer is None:
            return
        answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer).strip() or "这次追问没答上来，换个问法试试。"
        await send_plain_text(event, answer)
        self.store.append_history(record["id"], question, answer)
