from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "src" / "kanban-flow"
API_PATH = PLUGIN_ROOT / "dashboard" / "plugin_api.py"
STORE_PATH = PLUGIN_ROOT / "store.py"


def load_module(name: str, path: Path):
    assert path.exists(), f"{path.name} is missing"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_pulse_snapshot_is_cursor_based_and_redacted(tmp_path: Path) -> None:
    store = load_module("kanban_flow_api_store_test", STORE_PATH)
    api = load_module("kanban_flow_plugin_api_test", API_PATH)
    db_path = tmp_path / "activity.sqlite3"
    store.record_pulse(
        db_path=db_path,
        source_task_id="source",
        target_task_id="target",
        board="research",
        tool_call_id="call-1",
        session_id="secret-session-id",
        now=100.0,
    )

    snapshot = api._pulse_snapshot(
        db_path=db_path,
        after_id=0,
        board="research",
        now=lambda: 200.0,
    )

    assert snapshot == {
        "pulses": [
            {
                "id": 1,
                "source_task_id": "source",
                "target_task_id": "target",
                "board": "research",
                "created_at": 100.0,
            }
        ],
        "cursor": 1,
        "server_time": 200.0,
    }
    assert "session" not in str(snapshot)
    assert api._pulse_snapshot(
        db_path=db_path,
        after_id=1,
        board="research",
        now=lambda: 201.0,
    ) == {
        "pulses": [],
        "cursor": 1,
        "server_time": 201.0,
    }


def test_pulse_snapshot_without_board_filter_returns_all_boards(tmp_path: Path) -> None:
    store = load_module("kanban_flow_api_store_all_test", STORE_PATH)
    api = load_module("kanban_flow_plugin_api_all_test", API_PATH)
    db_path = tmp_path / "activity.sqlite3"
    for index, board in enumerate(("research", "ops"), start=1):
        store.record_pulse(
            db_path=db_path,
            source_task_id=f"source-{index}",
            target_task_id=f"target-{index}",
            board=board,
            tool_call_id=f"call-{index}",
            session_id="session",
            now=float(index),
        )

    snapshot = api._pulse_snapshot(db_path=db_path, after_id=0, board=None)

    assert [pulse["board"] for pulse in snapshot["pulses"]] == ["research", "ops"]
    assert snapshot["cursor"] == 2


def test_pulse_snapshot_reports_backend_clock_for_remote_clients(tmp_path: Path) -> None:
    api = load_module("kanban_flow_plugin_api_clock_test", API_PATH)

    snapshot = api._pulse_snapshot(
        db_path=tmp_path / "activity.sqlite3",
        after_id=0,
        board=None,
        now=lambda: 1234.5,
    )

    assert snapshot["server_time"] == 1234.5


def test_router_exposes_health_pulses_and_graph_routes() -> None:
    api = load_module("kanban_flow_plugin_api_routes_test", API_PATH)

    paths = {route.path for route in api.router.routes}

    assert paths == {"/health", "/pulses", "/graph"}


def test_graph_snapshot_serializes_visible_parent_to_child_edges() -> None:
    api = load_module("kanban_flow_plugin_api_graph_test", API_PATH)
    tasks = [
        SimpleNamespace(id="parent", title="Parent", status="running", assignee="lead", priority=3),
        SimpleNamespace(id="child", title="Child", status="ready", assignee="worker", priority=2),
    ]

    snapshot = api._serialize_graph(
        board="research",
        tasks=tasks,
        child_ids=lambda task_id: ["child", "filtered-out"] if task_id == "parent" else [],
    )

    assert snapshot == {
        "board": "research",
        "tasks": [
            {"id": "parent", "title": "Parent", "status": "running", "assignee": "lead", "priority": 3},
            {"id": "child", "title": "Child", "status": "ready", "assignee": "worker", "priority": 2},
        ],
        "edges": [{"source": "parent", "target": "child"}],
    }


def test_graph_snapshot_uses_board_connection_and_closes_it() -> None:
    api = load_module("kanban_flow_plugin_api_connection_test", API_PATH)
    connection = sqlite3.connect(":memory:")
    seen_boards: list[str] = []
    tasks = [SimpleNamespace(id="task", title="Task", status="todo", assignee=None, priority=1)]

    snapshot = api._graph_snapshot(
        board="research",
        connect=lambda board: (seen_boards.append(board), connection)[1],
        list_tasks=lambda conn: tasks,
        child_ids=lambda conn, task_id: [],
    )

    assert snapshot["tasks"][0]["id"] == "task"
    assert seen_boards == ["research"]
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_default_graph_snapshot_reads_clean_core_kanban_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = load_module("kanban_flow_plugin_api_core_test", API_PATH)
    from hermes_cli import kanban_db

    monkeypatch.setenv("HERMES_KANBAN_DB", str(tmp_path / "board.sqlite3"))
    monkeypatch.delenv("HERMES_KANBAN_BOARD", raising=False)
    conn = kanban_db.connect(board="research")
    try:
        parent_id = kanban_db.create_task(conn, title="Parent", priority=3)
        child_id = kanban_db.create_task(conn, title="Child", priority=2)
        kanban_db.link_tasks(conn, parent_id, child_id)
    finally:
        conn.close()

    snapshot = api._default_graph_snapshot("research")

    assert {task["id"] for task in snapshot["tasks"]} == {parent_id, child_id}
    assert snapshot["edges"] == [{"source": parent_id, "target": child_id}]
