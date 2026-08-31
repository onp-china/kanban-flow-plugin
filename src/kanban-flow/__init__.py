"""Kanban Flow unified plugin: capture successful task-to-task comments."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

from .store import list_pulses, record_pulse


logger = logging.getLogger(__name__)
_DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "activity.sqlite3"


def _on_post_tool_call(
    tool_name: str = "",
    args: Optional[dict[str, Any]] = None,
    result: Any = None,
    task_id: str = "",
    session_id: str = "",
    tool_call_id: str = "",
    status: str = "",
    *,
    db_path: Optional[Path] = None,
    clock: Callable[[], float] = time.time,
    **_: Any,
) -> None:
    """Record one redacted source→target pulse after a successful comment."""
    del result
    if tool_name != "kanban_comment" or status != "ok":
        return
    payload = args if isinstance(args, dict) else {}
    target_task_id = str(payload.get("task_id") or "").strip()
    source_task_id = str(task_id or "").strip()
    if not source_task_id or not target_task_id or source_task_id == target_task_id:
        return
    call_id = str(tool_call_id or "").strip()
    try:
        record_pulse(
            db_path=db_path or _DEFAULT_DB_PATH,
            source_task_id=source_task_id,
            target_task_id=target_task_id,
            board=str(payload.get("board") or os.environ.get("HERMES_KANBAN_BOARD") or ""),
            tool_call_id=call_id,
            session_id=str(session_id or ""),
            now=float(clock()),
        )
    except Exception as exc:  # best-effort observer: never break the tool call
        logger.debug("kanban-flow pulse capture failed: %s", exc)


def register(ctx: Any) -> None:
    ctx.register_hook("post_tool_call", _on_post_tool_call)


__all__ = ["list_pulses", "register"]
