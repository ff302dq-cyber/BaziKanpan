from __future__ import annotations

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

from ._ledger_shim import billed_generate
from .core import guard
from .core import prompt_mp as mp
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
from .core.parse import ChartRequest, detect_category, parse_request
from .core.prompt import build_followup_prompt, build_reading_prompt, split_sections
from .core.store import ReadingStore

PLUGIN_NAME = "astrbot_plugin_bazi_kanpan"
VERSION = "1.3.0"
SHANGHAI = ZoneInfo("Asia/Shanghai")
CMD = {"盲派": "mp", "子平": "zp"}
COMPARE_CMD = "dz"
CMD_RE = re.compile(r"^\s*/?\s*(mp|zp|dz)(?:\s+|$)([\s\S]*)$", re.I)

HELP = """用法（{cmd} 后面跟盘，再跟想说的话，可以不写）：
- 四柱：/{cmd} 辛巳 庚寅 戊申 戊午 女 看看事业
- 公历生日：/{cmd} 2001-02-14 13:20 女 北京 今年感情怎么样
盘后面想写什么都行：盘主的职业、在读还是上班、经历、哪年结过婚换过工作、现在走什么运、出生地和几点出生，再加上想问的事，问得越具体拆得越细。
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
    "八字看盘：庚盲派做功（先锁结构再断事）、己子平格局，技能全文进提示词，代码算事实包",
    VERSION,
    "https://github.com/ff302dq-cyber/BaziKanpan",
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

    async def _llm(self, event: AstrMessageEvent, prompt: str, billed: bool = True) -> str | None:
        """billed=False：同一次看盘里的第二段、重生成、打回改写，默认不再单独扣费"""
        kwargs = {"chat_provider_id": await self._provider_id(event), "prompt": prompt}
        persona = await self._persona(event)
        if persona:
            kwargs["system_prompt"] = persona
        if billed or bool(self.config.get("bill_every_call", False)):
            resp = await billed_generate(self.context, event, "bazi", **kwargs)
            if resp is None:  # 话费不足：账本那边已经提醒过了
                return None
        else:
            resp = await self.context.llm_generate(**kwargs)
        return str(getattr(resp, "completion_text", "") or "").strip()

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

        uid = str(event.get_sender_id())
        archive = self.store.archive(uid, " ".join(req.pillars), req.gender) if req.mode == "pillars" else {}
        now = self._now(event)
        try:
            bundle = await build_bundle(req, school, now.year, now.month, archive)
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
        try:
            if school == "盲派":
                done = await self._reading_mangpai(event, req, bundle, uid, user_name)
            else:
                done = await self._reading_ziping(event, bundle, user_name)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 模型调用失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "这次没看出来，模型那边出了点问题，稍后再试。")
            return
        if done is None:
            return
        texts, answer, card = done
        header = self._header(user_name, school, bundle)
        if bool(self.config.get("show_header", True)):
            texts.insert(0, "\n".join(header))
        rid = self.store.add(
            user_id=uid, group_id=str(event.get_group_id() or ""),
            user_name=user_name, school=school, pillars=" ".join(bundle.pillars), gender=bundle.gender,
            source="\n".join(header[2:]), facts=bundle.facts, question=bundle.question, answer=answer,
            card=json.dumps(card, ensure_ascii=False) if card else "",
        )
        mid = await self._send(event, texts, self._node_name())
        if mid:
            self.store.link_message(rid, mid)

    # ---------- 己：一次出全文 ----------
    async def _reading_ziping(self, event, bundle: ChartBundle, user_name: str):
        def build(note: str = "") -> str:
            return build_reading_prompt(
                bundle, user_name, self._node_name(), self._max_chars(bundle), self._banned(),
                str(self.config.get("extra_instructions", "") or ""), str(self.config.get("tone", "") or ""),
                retry_note=note,
            )

        answer = await self._llm(event, build())
        if answer is None:
            return None
        if not answer:
            await send_plain_text(event, "这次没看出来，模型返回了空白，稍后再试。")
            return None
        answer = await self._no_scores(event, answer, build)
        return split_sections(answer) + bundle.tail_notes, answer, None

    async def _no_scores(self, event, answer: str, build) -> str:
        """己和子平对照：出现打分计分的说法就重来一次，还有就删掉那一句"""
        hits = guard.scan_scores(answer)
        if not hits:
            return answer
        logger.info(f"[Bazi] 子平输出里有打分的说法，重新生成：{guard.describe(hits)}")
        again = await self._llm(event, build(f"上一次的输出里出现了{guard.describe(hits)}。这次不要打分、计分，强弱轻重直接用字说清。"), billed=False)
        if again:
            answer = again
        hits = guard.scan_scores(answer)
        return guard.strip_sentences(answer, hits) if hits else answer

    def _max_chars(self, bundle: ChartBundle) -> int:
        if bundle.question.strip():
            return self._int("question_max_chars", 3000)
        return self._int("max_chars", 1800)

    # ---------- 庚：先锁结构，再断事 ----------
    async def _lock_card(self, event, bundle: ChartBundle, user_name: str, archive: dict):
        """第一段。返回 (card, 是否已扣费成功)；话费不足返回 (None, False)"""
        prompt = mp.build_card_prompt(bundle, user_name, self._node_name(), archive)
        raw = await self._llm(event, prompt)
        if raw is None:
            return None, False
        card = mp.parse_card(raw)
        if card is None:  # JSON 没解析出来，再要一次
            raw = await self._llm(event, prompt + "\n\n上一次没有输出合法的 JSON，这次只输出 JSON 对象本身。", billed=False)
            card = mp.parse_card(raw or "")
        if card is not None:
            text = json.dumps({k: v for k, v in card.items() if k != "档案更新"}, ensure_ascii=False)
            hits = guard.scan(text)
            if hits:
                note = f"\n\n上一次的结构里用了{guard.describe(hits)}，这次一个都不许出现。只输出 JSON。"
                again = mp.parse_card(await self._llm(event, prompt + note, billed=False) or "")
                card = again or card
                hits = guard.scan(json.dumps(card, ensure_ascii=False))
                if hits:
                    card = _clean_card(card, hits)
            card = mp.finish_card(card)
        return card, True

    async def _reading_mangpai(self, event, req: ChartRequest, bundle: ChartBundle, uid: str, user_name: str):
        pillars = " ".join(bundle.pillars)
        before = self.store.archive(uid, pillars, bundle.gender)
        # 这次群友自己给的出生地、钟表时间、日期，先记进档
        given = {}
        if bundle.birth_place:
            given["出生地"] = bundle.birth_place
        if bundle.clock_time:
            given["钟表时间"] = bundle.clock_time
        if req.mode == "solar":
            given["出生日期"] = req.date
        archive = self.store.merge_archive(uid, pillars, bundle.gender, given) if given else before

        card, ok = await self._lock_card(event, bundle, user_name, archive)
        if not ok:
            return None
        update = dict((card or {}).get("档案更新") or {})
        if not str(update.get("大类", "") or "").strip():
            update["大类"] = detect_category(bundle.question)
        archive = self.store.merge_archive(uid, pillars, bundle.gender, update)

        def build(note: str = "") -> str:
            return mp.build_reading_prompt(
                bundle, card or {}, archive, user_name, self._node_name(),
                self._max_chars(bundle), self._banned(),
                str(self.config.get("extra_instructions", "") or ""), str(self.config.get("tone", "") or ""),
                retry_note=note,
            )

        answer = await self._llm(event, build(), billed=False)
        if not answer:
            await send_plain_text(event, "这次没看出来，模型返回了空白，稍后再试。")
            return None
        answer = await self._enforce(event, answer, bundle.facts, card, build, apology=False)
        texts = []
        card_text = mp.render_card(card or {})
        if card_text and bool(self.config.get("show_card", True)):
            texts.append(card_text)
        texts += split_sections(answer)
        texts += bundle.tail_notes
        return texts, answer, card

    async def _enforce(self, event, answer: str, facts: str, card, build, apology: bool) -> str:
        """禁词兜底：命中就整篇重来一次；还命中就把命中的那几段打回改写；再不行删掉那一句"""
        extra = _term_extra(card)
        answer = "\n\n".join(split_sections(answer))  # 先规整成和切段一致的样子，段号才对得上
        hits = guard.scan(answer, facts, apology=apology, extra=extra)
        if not hits:
            return answer
        logger.info(f"[Bazi] 输出命中禁词，重新生成：{guard.describe(hits)}")
        note = f"上一次的输出里出现了{guard.describe(hits)}。这次一个都不许出现，按主功的加功、破功和体用字的变动来断。"
        again = await self._llm(event, build(note), billed=False)
        if again:
            answer = "\n\n".join(split_sections(again))
        hits = guard.scan(answer, facts, apology=apology, extra=extra)
        if not hits:
            return answer
        logger.info(f"[Bazi] 重新生成后仍命中，打回改写：{guard.describe(hits)}")
        parts = split_sections(answer) if not apology else [answer]
        bad = {h.section for h in hits}
        for i, sec in enumerate(parts):
            sec_hits = [h for h in hits if h.section == i] if not apology else hits
            if i not in bad and not apology:
                continue
            fixed = await self._llm(
                event, mp.build_rewrite_prompt(sec, guard.describe(sec_hits), card or {}, self._node_name(), apology),
                billed=False,
            )
            if fixed:
                parts[i] = fixed.strip()
        answer = "\n\n".join(parts)
        hits = guard.scan(answer, facts, apology=apology, extra=extra)
        if hits:
            logger.warning(f"[Bazi] 改写后仍命中，删掉相关句子：{guard.describe(hits)}")
            answer = guard.strip_sentences(answer, hits)
        return answer

    # ---------- 庚的子平对照 ----------
    async def _handle_compare(self, event: AstrMessageEvent):
        event.should_call_llm(False)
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
        tone = str(self.config.get("tone", "") or "") or mp.TONE.replace("【口吻】\n", "")

        def build(note: str = "") -> str:
            return build_reading_prompt(
                bundle, user_name, self._node_name(), self._max_chars(bundle), self._banned(),
                str(self.config.get("extra_instructions", "") or ""), tone, compare=True, retry_note=note,
            )

        try:
            answer = await self._llm(event, build())
            if answer:
                answer = await self._no_scores(event, answer, build)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 子平对照失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "这次子平对照没看出来，稍后再试。")
            return
        if not answer:
            return
        header = self._header(user_name, "子平对照（另说，和盲派主断分开看）", bundle)
        texts = ["\n".join(header)] + split_sections(answer) + bundle.tail_notes
        await self._send(event, texts, f"{self._node_name()} 子平对照")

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
        sender = str(event.get_sender_id())
        if bool(self.config.get("followup_same_user_only", False)) and sender != record["user_id"]:
            await send_plain_text(event, "这张盘只接受盘主本人追问。")
            return
        history = json.loads(record.get("history") or "[]")
        limit = self._int("followup_max_count", 5)
        if limit and len(history) >= limit:
            await send_plain_text(event, "这张盘能追问的次数用完了，想接着看就重新发一次盘。")
            return
        user_name = await display_name(event)
        try:
            if record["school"] == "盲派":
                answer = await self._followup_mangpai(event, record, history, question, user_name, sender)
            else:
                zp_prompt = build_followup_prompt(
                    record, history, question, user_name, self._node_name(),
                    self._int("followup_max_chars", 600), self._banned(),
                    str(self.config.get("extra_instructions", "") or ""),
                    str(self.config.get("tone", "") or ""),
                )
                answer = await self._llm(event, zp_prompt)
                if answer:
                    answer = await self._no_scores(
                        event, answer, lambda note="": zp_prompt + (f"\n\n【这次要特别注意】\n{note}" if note else ""))
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[Bazi] 追问失败: {type(exc).__name__}: {exc}", exc_info=True)
            await send_plain_text(event, "这次追问没答上来，稍后再试。")
            return
        if answer is None:
            return
        answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer).strip() or "这次追问没答上来，换个问法试试。"
        await send_plain_text(event, answer)
        self.store.append_history(record["id"], question, answer)

    async def _followup_mangpai(self, event, record: dict, history: list, question: str, user_name: str, sender: str):
        try:
            card = json.loads(record.get("card") or "{}")
        except json.JSONDecodeError:
            card = {}
        owner = record["user_id"]
        is_owner = sender == owner
        archive = self.store.archive(owner, record["pillars"], record["gender"])
        if is_owner:  # 先把这句话里说得很明白的大类记上，这次就按它答
            cat = detect_category(question)
            if cat:
                archive = self.store.merge_archive(owner, record["pillars"], record["gender"], {"大类": cat})

        def build(note: str = "") -> str:
            return mp.build_followup_prompt(
                record, card, archive, history, question, user_name, self._node_name(),
                self._int("followup_max_chars", 600), self._banned(),
                str(self.config.get("extra_instructions", "") or ""), str(self.config.get("tone", "") or ""),
                is_owner=is_owner, retry_note=note,
            )

        raw = await self._llm(event, build())
        if raw is None:
            return None
        body, update = mp.split_followup(raw)

        async def regen(note: str) -> str:
            nonlocal update
            again = await self._llm(event, build(note), billed=False)
            b2, u2 = mp.split_followup(again or "")
            if u2:
                update = u2
            return b2

        hits = guard.scan(body, apology=True, extra=_term_extra(card))
        if hits:
            note = f"上一次的回答里出现了{guard.describe(hits)}。这次一个都不许出现。"
            body = (await regen(note)) or body
            hits = guard.scan(body, apology=True, extra=_term_extra(card))
            if hits:
                fixed = await self._llm(event, mp.build_rewrite_prompt(
                    body, guard.describe(hits), card, self._node_name(), apology=True), billed=False)
                body = (fixed or body).strip()
                hits = guard.scan(body, apology=True, extra=_term_extra(card))
                if hits:
                    body = guard.strip_sentences(body, hits)
        if is_owner and update:
            self.store.merge_archive(owner, record["pillars"], record["gender"], update)
        return body


def _term_extra(card) -> tuple:
    """主功和候选功里没有一个是制局，就不该出现捕神、贼神"""
    if not card:
        return ()
    gongs = [card.get("主功") or {}] + [c for c in (card.get("候选功") or []) if isinstance(c, dict)]
    if any(isinstance(g, dict) and g and mp.is_zhi(g) for g in gongs):
        return ()
    why = "这张盘没有制局，捕神贼神只用于制局"
    return (("捕神", why), ("贼神", why))


def _clean_card(card, hits):
    """结构里改不掉的子平词，连句子一起删掉"""
    if isinstance(card, dict):
        return {k: _clean_card(v, hits) for k, v in card.items()}
    if isinstance(card, list):
        return [_clean_card(v, hits) for v in card]
    if isinstance(card, str):
        return guard.strip_sentences(card, hits)
    return card
