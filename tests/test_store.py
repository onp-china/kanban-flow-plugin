from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "src" / "kanban-flow"
STORE_PATH = PLUGIN_ROOT / "store.py"


def load_store():
    assert STORE_PATH.exists(), "store.py is missing"
    spec = importlib.util.spec_from_file_location("kanban_flow_store_test", STORE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_store_persists_redacted_pulse_and_reads_by_cursor(tmp_path: Path) -> None:
    store = load_store()
    db_path = tmp_path / "跨平台 data" / "activity.sqlite3"

    pulse_id = store.record_pulse(
        db_path=db_path,
        source_task_id="task-source",
        target_task_id="task-target",
        board="research",
        tool_call_id="call-1",
        session_id="SESSION-MUST-NOT-BE-STORED",
        now=1000.25,
    )

    assert pulse_id == 1
    assert store.list_pulses(db_path=db_path, after_id=0, board="research") == [
        {
            "id": 1,
            "source_task_id": "task-source",
            "target_task_id": "task-target",
            "board": "research",
            "created_at": 1000.25,
        }
    ]
    assert store.list_pulses(db_path=db_path, after_id=1, board="research") == []

    raw_db = db_path.read_bytes()
    assert b"comment body must never be stored" not in raw_db
    assert b"SESSION-MUST-NOT-BE-STORED" not in raw_db


def test_store_deduplicates_replayed_tool_call(tmp_path: Path) -> None:
    store = load_store()
    db_path = tmp_path / "activity.sqlite3"
    kwargs = {
        "db_path": db_path,
        "source_task_id": "source",
        "target_task_id": "target",
        "board": "",
        "tool_call_id": "same-call",
        "session_id": "session",
        "now": 5.0,
    }

    first = store.record_pulse(**kwargs)
    second = store.record_pulse(**kwargs)

    assert first == 1
    assert second == 1
    assert [pulse["id"] for pulse in store.list_pulses(db_path=db_path)] == [1]


def test_store_lists_all_boards_when_filter_is_omitted(tmp_path: Path) -> None:
    store = load_store()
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

    assert [pulse["board"] for pulse in store.list_pulses(db_path=db_path)] == ["research", "ops"]
    assert [pulse["board"] for pulse in store.list_pulses(db_path=db_path, board="research")] == ["research"]


def test_store_limits_initial_snapshot_to_most_recent_pulses(tmp_path: Path) -> None:
    store = load_store()
    db_path = tmp_path / "activity.sqlite3"
    for index in range(3):
        store.record_pulse(
            db_path=db_path,
            source_task_id="source",
            target_task_id="target",
            board="research",
            tool_call_id=f"call-{index}",
            session_id="session",
            now=float(index),
        )

    pulses = store.list_pulses(db_path=db_path, after_id=0, limit=2)

    assert [pulse["id"] for pulse in pulses] == [2, 3]
