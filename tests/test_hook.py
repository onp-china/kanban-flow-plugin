from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "src" / "kanban-flow"
INIT_PATH = PLUGIN_ROOT / "__init__.py"


def load_plugin():
    assert INIT_PATH.exists(), "plugin __init__.py is missing"
    name = "kanban_flow_plugin_test"
    for module_name in list(sys.modules):
        if module_name == name or module_name.startswith(f"{name}."):
            sys.modules.pop(module_name)
    spec = importlib.util.spec_from_file_location(
        name,
        INIT_PATH,
        submodule_search_locations=[str(PLUGIN_ROOT)],
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_successful_comment_hook_records_exact_source_to_target(tmp_path: Path) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "plugin data" / "activity.sqlite3"

    plugin._on_post_tool_call(
        tool_name="kanban_comment",
        args={"task_id": "target-task", "body": "private message", "board": "research"},
        result='{"ok": true}',
        task_id="source-task",
        session_id="session-1",
        tool_call_id="call-1",
        status="ok",
        db_path=db_path,
        clock=lambda: 1234.5,
    )

    assert plugin.list_pulses(db_path=db_path, after_id=0, board="research") == [
        {
            "id": 1,
            "source_task_id": "source-task",
            "target_task_id": "target-task",
            "board": "research",
            "created_at": 1234.5,
        }
    ]
    assert b"private message" not in db_path.read_bytes()


def test_failed_comment_does_not_record_pulse(tmp_path: Path) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "activity.sqlite3"

    plugin._on_post_tool_call(
        tool_name="kanban_comment",
        args={"task_id": "target", "body": "not delivered"},
        result='{"error": "failed"}',
        task_id="source",
        session_id="session",
        tool_call_id="call-failed",
        status="error",
        db_path=db_path,
        clock=lambda: 10.0,
    )

    assert plugin.list_pulses(db_path=db_path, after_id=0) == []


def test_other_successful_tool_does_not_record_pulse(tmp_path: Path) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "activity.sqlite3"

    plugin._on_post_tool_call(
        tool_name="kanban_complete",
        args={"task_id": "target", "body": "summary"},
        result='{"ok": true}',
        task_id="source",
        tool_call_id="call-other",
        status="ok",
        db_path=db_path,
        clock=lambda: 11.0,
    )

    assert plugin.list_pulses(db_path=db_path, after_id=0) == []


def test_comment_to_same_task_does_not_record_pulse(tmp_path: Path) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "activity.sqlite3"

    plugin._on_post_tool_call(
        tool_name="kanban_comment",
        args={"task_id": "same-task", "body": "private note"},
        result='{"ok": true}',
        task_id="same-task",
        tool_call_id="call-self",
        status="ok",
        db_path=db_path,
        clock=lambda: 12.0,
    )

    assert plugin.list_pulses(db_path=db_path, after_id=0) == []


def test_comment_uses_worker_board_when_argument_is_omitted(tmp_path: Path, monkeypatch) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "activity.sqlite3"
    monkeypatch.setenv("HERMES_KANBAN_BOARD", "research")

    plugin._on_post_tool_call(
        tool_name="kanban_comment",
        args={"task_id": "target", "body": "message"},
        result='{"ok": true}',
        task_id="source",
        tool_call_id="call-board-env",
        status="ok",
        db_path=db_path,
        clock=lambda: 13.0,
    )

    pulses = plugin.list_pulses(db_path=db_path, after_id=0, board="research")
    assert len(pulses) == 1
    assert pulses[0]["board"] == "research"


def test_comment_missing_either_endpoint_does_not_record_pulse(tmp_path: Path) -> None:
    plugin = load_plugin()
    db_path = tmp_path / "activity.sqlite3"
    for index, (source, args) in enumerate((
        ("", {"task_id": "target", "body": "message"}),
        ("source", {"body": "message"}),
    )):
        plugin._on_post_tool_call(
            tool_name="kanban_comment",
            args=args,
            result='{"ok": true}',
            task_id=source,
            tool_call_id=f"call-missing-{index}",
            status="ok",
            db_path=db_path,
            clock=lambda: 14.0,
        )

    assert plugin.list_pulses(db_path=db_path, after_id=0) == []
