"""HTTP API for the Kanban Flow paired desktop plugin."""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from fastapi import APIRouter, Query


_PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_DB_PATH = _PLUGIN_ROOT / "data" / "activity.sqlite3"
router = APIRouter()


def _load_store():
    name = "kanban_flow_runtime_store"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    path = _PLUGIN_ROOT / "store.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("kanban-flow store module is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _pulse_snapshot(
    *,
    db_path: Path,
    after_id: int,
    board: str | None,
    now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    pulses = _load_store().list_pulses(
        db_path=db_path,
        after_id=max(0, int(after_id)),
        board=board,
    )
    cursor = pulses[-1]["id"] if pulses else max(0, int(after_id))
    return {"pulses": pulses, "cursor": cursor, "server_time": float(now())}


def _serialize_graph(
    *,
    board: str,
    tasks: Iterable[Any],
    child_ids: Callable[[str], Iterable[str]],
) -> dict[str, Any]:
    task_list = list(tasks)
    visible_ids = {str(task.id) for task in task_list}
    serialized_tasks = [
        {
            "id": str(task.id),
            "title": str(task.title),
            "status": str(task.status),
            "assignee": task.assignee,
            "priority": int(task.priority),
        }
        for task in task_list
    ]
    edges = [
        {"source": str(task.id), "target": str(child_id)}
        for task in task_list
        for child_id in child_ids(str(task.id))
        if str(child_id) in visible_ids
    ]
    return {"board": board or "", "tasks": serialized_tasks, "edges": edges}


def _graph_snapshot(
    *,
    board: str,
    connect: Callable[[str], Any],
    list_tasks: Callable[[Any], Iterable[Any]],
    child_ids: Callable[[Any, str], Iterable[str]],
) -> dict[str, Any]:
    conn = connect(board or "")
    try:
        tasks = list(list_tasks(conn))
        return _serialize_graph(
            board=board,
            tasks=tasks,
            child_ids=lambda task_id: child_ids(conn, task_id),
        )
    finally:
        conn.close()


def _default_graph_snapshot(board: str) -> dict[str, Any]:
    from hermes_cli import kanban_db

    return _graph_snapshot(
        board=board,
        connect=lambda selected: kanban_db.connect(board=selected or None),
        list_tasks=lambda conn: kanban_db.list_tasks(conn),
        child_ids=lambda conn, task_id: kanban_db.child_ids(conn, task_id),
    )


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "plugin": "kanban-flow"}


@router.get("/pulses")
def pulses(
    after_id: int = Query(default=0, ge=0),
    board: str | None = Query(default=None),
) -> dict[str, Any]:
    return _pulse_snapshot(db_path=_DEFAULT_DB_PATH, after_id=after_id, board=board)


@router.get("/graph")
def graph(board: str = Query(default="")) -> dict[str, Any]:
    return _default_graph_snapshot(board)
