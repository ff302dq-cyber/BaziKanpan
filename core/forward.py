from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ForwardSendResult:
    status: str
    message_id: str | None = None
    error: str = ""


def _extract_message_id(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    data = result.get("data", result)
    if isinstance(data, dict):
        value = data.get("message_id") or data.get("id")
        return str(value) if value is not None else None
    return None


def _explicit_failure(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    retcode = result.get("retcode")
    status = str(result.get("status", "")).lower()
    return retcode not in (None, 0, "0") or status in {"failed", "error"}


async def send_reading_forward(
    event: Any,
    texts: list[str],
    node_name: str,
) -> ForwardSendResult:
    import astrbot.api.message_components as Comp

    bot_id = str(event.get_self_id() or "0")
    nodes = [
        Comp.Node(uin=bot_id, name=node_name, content=[Comp.Plain(text=text)])
        for text in texts
    ]
    payload = await Comp.Nodes(nodes=nodes).to_dict()
    group_id = str(event.get_group_id() or "")
    action = "send_group_forward_msg" if group_id else "send_private_forward_msg"
    if group_id:
        payload["group_id"] = group_id
    else:
        payload["user_id"] = str(event.get_sender_id())
    payload["self_id"] = bot_id
    try:
        result = await event.bot.api.call_action(action, **payload)
    except (asyncio.TimeoutError, TimeoutError) as exc:
        return ForwardSendResult("unknown", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - 未收到 retcode 时无法确认平台是否已经发送
        error = f"{type(exc).__name__}: {exc}"
        return ForwardSendResult("unknown", error=error)
    if _explicit_failure(result):
        return ForwardSendResult("failed", error=str(result))
    return ForwardSendResult("sent", _extract_message_id(result))


async def send_plain_text(event: Any, text: str) -> None:
    from astrbot.api.event import MessageChain
    from astrbot.api.message_components import Plain

    await event.send(MessageChain([Plain(text=text)]))
