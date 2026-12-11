"""直接调用提供商的 text_chat，自己跑联网搜索的工具调用循环（和 kp 插件同一套）。"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from astrbot.api import logger

from .search import TOOL_NAME, SearchUnavailable, WebSearcher, build_toolset

# 搜索轮数用完以后，模型如果还要搜，给它回这句
LIMIT_NOTE = "本次回答的搜索次数已用完，无法继续搜索。"
_EXTRA_STEPS = 2


class ModelError(Exception):
    """要原样告诉群友的错误"""


class Insufficient(Exception):
    """话费不足，账本那边已经提醒过了"""


# chat(kwargs, step) -> LLMResponse；step 从 0 开始，计费由调用方按 step 决定；返回 None 表示话费不足
ChatFn = Callable[[dict, int], Awaitable[Any]]


async def run_chat(
    *,
    chat: ChatFn,
    event: Any,
    system_prompt: str,
    prompt: str,
    searcher: WebSearcher | None,
    max_tool_rounds: int,
) -> str:
    from astrbot.core.agent.message import (
        AssistantMessageSegment,
        TextPart,
        ThinkPart,
        ToolCallMessageSegment,
    )
    from astrbot.core.provider.entities import ToolCallsResult

    func_tool = build_toolset() if searcher else None
    tool_results: list[Any] = []
    tool_rounds = 0
    max_tool_rounds = max(int(max_tool_rounds), 0)

    for step in range(max_tool_rounds + _EXTRA_STEPS + 1):
        kwargs: dict[str, Any] = {"prompt": prompt, "contexts": [], "system_prompt": system_prompt or None}
        if func_tool is not None:
            kwargs["func_tool"] = func_tool
        if tool_results:
            kwargs["tool_calls_result"] = tool_results

        resp = await chat(kwargs, step)
        if resp is None:
            raise Insufficient()
        if getattr(resp, "role", "") == "err":
            raise ModelError(str(resp.completion_text or "模型返回了错误").strip()[:300])

        names = list(getattr(resp, "tools_call_name", None) or [])
        text = str(resp.completion_text or "").strip()
        if not names:
            if not text:
                raise ModelError("模型返回了空内容")
            return text

        args_list = list(getattr(resp, "tools_call_args", None) or [])
        ids = list(getattr(resp, "tools_call_ids", None) or [])
        over_limit = tool_rounds >= max_tool_rounds
        results = []
        for idx, name in enumerate(names):
            call_id = ids[idx] if idx < len(ids) else f"call_{idx}"
            args = args_list[idx] if idx < len(args_list) else {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {"query": args}
            content = LIMIT_NOTE if over_limit else await _exec_tool(searcher, event, name, args)
            results.append(ToolCallMessageSegment(role="tool", tool_call_id=call_id, content=content))
        if not over_limit:
            tool_rounds += 1

        parts = []
        if resp.reasoning_content is not None or resp.reasoning_signature:
            parts.append(ThinkPart(think=resp.reasoning_content or "", encrypted=resp.reasoning_signature))
        if text:
            parts.append(TextPart(text=text))
        tool_results.append(
            ToolCallsResult(
                tool_calls_info=AssistantMessageSegment(
                    tool_calls=resp.to_openai_tool_calls_model(),
                    content=parts or None,
                ),
                tool_calls_result=results,
            )
        )

    raise ModelError("模型反复要求搜索，没能给出最终回答")


async def _exec_tool(searcher: WebSearcher | None, event: Any, name: str, args: dict) -> str:
    if name != TOOL_NAME or searcher is None:
        return f"没有名为 {name} 的工具。"
    query = str((args or {}).get("query", "") or "")
    try:
        result = await searcher.search(event, query)
        logger.info(f"[Bazi] 搜索：{query[:60]}")
        return result
    except SearchUnavailable as exc:
        return f"搜索不可用：{exc}"
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[Bazi] 搜索失败：{type(exc).__name__}: {exc}")
        return f"搜索失败：{type(exc).__name__}: {str(exc)[:200]}"
