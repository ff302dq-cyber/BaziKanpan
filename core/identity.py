from __future__ import annotations

import hashlib
import inspect
import re
from typing import Any


def get_wake_prefixes(context: Any) -> list[str]:
    try:
        config = context.get_config()
        value = config.get("wake_prefix", None)
        if value is None:
            value = config.get("provider_settings", {}).get("wake_prefix", None)
        if isinstance(value, list):
            return [str(item) for item in value if str(item)]
        if isinstance(value, str) and value:
            return [value]
    except Exception:  # noqa: BLE001, S110 - 无框架 logger 的纯兼容工具
        pass
    # 指令是否唤醒由 AstrBot 自己的 command filter 判断；取不到配置时不猜前缀。
    return []


def extract_command_question(text: str, wake_prefixes: list[str]) -> str | None:
    body = str(text or "").strip()
    for prefix in sorted(wake_prefixes, key=len, reverse=True):
        if prefix and body.startswith(prefix):
            body = body[len(prefix) :].lstrip()
            break
    match = re.match(r"^ly(?:\s+([\s\S]*))?$", body, re.IGNORECASE)
    if not match:
        return None
    return str(match.group(1) or "").strip() or "今日运势"


def is_ly_command_text(text: str, wake_prefixes: list[str]) -> bool:
    return extract_command_question(text, wake_prefixes) is not None


def _component_type(component: Any) -> str:
    if isinstance(component, dict):
        return str(component.get("type", "")).lower()
    declared = getattr(component, "type", "") or ""
    declared = getattr(declared, "value", declared)  # AstrBot 的 ComponentType 是枚举，str() 会变成 ComponentType.At
    return str(declared).lower() or type(component).__name__.lower()


def explicitly_mentions_bot(event: Any) -> bool:
    """只认当前消息链里明确指向 Bot 自身 QQ 的 At 组件。"""
    bot_id = str(event.get_self_id() or "").strip()
    if not bot_id:
        return False
    for component in getattr(event.message_obj, "message", None) or []:
        if _component_type(component) != "at":
            continue
        if isinstance(component, dict):
            data = component.get("data", {})
            values = (
                data.get("qq"),
                data.get("target"),
                data.get("id"),
            ) if isinstance(data, dict) else ()
        else:
            values = (
                getattr(component, "qq", None),
                getattr(component, "target", None),
                getattr(component, "id", None),
            )
        if any(str(value or "").strip() == bot_id for value in values):
            return True
    return False


def has_explicit_wake_prefix(event: Any, wake_prefixes: list[str]) -> bool:
    """从原始文本或当前 Plain 组件确认前缀，避免引用消息误报为唤醒。"""
    prefixes = [str(prefix) for prefix in wake_prefixes if str(prefix)]
    if not prefixes:
        return False
    candidates = [str(getattr(event, "message_str", "") or "")]
    for component in getattr(event.message_obj, "message", None) or []:
        component_type = _component_type(component)
        if component_type not in {"plain", "text"}:
            continue
        if isinstance(component, dict):
            data = component.get("data", {})
            value = data.get("text", "") if isinstance(data, dict) else ""
        else:
            value = getattr(component, "text", "")
        candidates.append(str(value or ""))
    raw = getattr(event.message_obj, "raw_message", None)
    if isinstance(raw, str):
        # OneBot CQ 原文通常以 Reply/At 片段开头；它们不属于用户正文。
        candidates.append(
            re.sub(
                r"^(?:\s*\[CQ:(?:reply|at),[^\]]+\])+\s*",
                "",
                raw,
                flags=re.IGNORECASE,
            )
        )
    elif isinstance(raw, dict):
        raw_text = raw.get("raw_message")
        if isinstance(raw_text, str):
            candidates.append(
                re.sub(r"^(?:\s*\[CQ:(?:reply|at),[^\]]+\])+\s*", "", raw_text, flags=re.IGNORECASE)
            )
    return any(
        candidate.lstrip().startswith(prefix)
        for candidate in candidates
        for prefix in prefixes
    )


def source_key(event: Any) -> str:
    platform = str(event.get_platform_name() or "unknown")
    bot_id = str(event.get_self_id() or "unknown")
    message_id = str(getattr(event.message_obj, "message_id", "") or "").strip()
    if not message_id:
        raw = repr(getattr(event.message_obj, "raw_message", ""))
        digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:16]
        message_id = f"missing-{getattr(event.message_obj, 'timestamp', 0)}-{digest}"
    return f"{platform}:{bot_id}:{message_id}"


def _get_field(obj: Any, key: str) -> str:
    if isinstance(obj, dict):
        return str(obj.get(key, "") or "").strip()
    return str(getattr(obj, key, "") or "").strip()


async def display_name(event: Any) -> str:
    senders = [getattr(event.message_obj, "sender", None)]
    raw = getattr(event.message_obj, "raw_message", None)
    raw_sender = (
        raw.get("sender") if isinstance(raw, dict) else getattr(raw, "sender", None)
    )
    if raw_sender is not None:
        senders.append(raw_sender)
    is_group = bool(str(event.get_group_id() or ""))
    if is_group:
        for sender in senders:
            card = _get_field(sender, "card")
            if card:
                return card
    for sender in senders:
        nickname = _get_field(sender, "nickname")
        if nickname:
            return nickname
    try:
        name = event.get_sender_name()
        if inspect.isawaitable(name):
            name = await name
        if str(name or "").strip():
            return str(name).strip()
    except Exception:  # noqa: BLE001, S110 - 昵称读取失败时按规定回退 QQ 号
        pass
    return str(event.get_sender_id() or "来客")


def reply_message_id(event: Any) -> str | None:
    for component in getattr(event.message_obj, "message", None) or []:
        if type(component).__name__ == "Reply" or str(
            getattr(component, "type", "")
        ).lower().endswith("reply"):
            value = getattr(component, "id", None)
            if value is not None:
                return str(value)
        if (
            isinstance(component, dict)
            and str(component.get("type", "")).lower() == "reply"
        ):
            data = component.get("data", {})
            value = data.get("id") if isinstance(data, dict) else None
            if value is not None:
                return str(value)
    raw = getattr(event.message_obj, "raw_message", None)
    if isinstance(raw, dict):
        reply = raw.get("reply")
        if isinstance(reply, dict) and reply.get("message_id") is not None:
            return str(reply["message_id"])
    return None
