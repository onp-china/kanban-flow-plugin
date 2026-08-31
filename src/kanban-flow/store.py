"""Cross-process communication pulse storage owned by the plugin."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


_SCHEMA = """
CREATE TABLE IF NOT EXISTS communication_pulses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_task_id TEXT NOT NULL,
    target_task_id TEXT NOT NULL,
    board TEXT NOT NULL DEFAULT '',
    tool_call_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_communication_pulses_board_id
ON communication_pulses(board, id);
"""


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(_SCHEMA)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_pulse(
    *,
    db_path: Path,
    source_task_id: str,
    target_task_id: str,
    board: str,
    tool_call_id: str,
    session_id: str,
    now: float,
) -> int:
    del session_id
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO communication_pulses (
                source_task_id, target_task_id, board,
                tool_call_id, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                source_task_id,
                target_task_id,
                board or "",
                tool_call_id,
                float(now),
            ),
        )
        if cursor.lastrowid:
            return int(cursor.lastrowid)
        row = conn.execute(
            "SELECT id FROM communication_pulses WHERE tool_call_id = ?",
            (tool_call_id,),
        ).fetchone()
        if row is None:  # pragma: no cover - guarded by the unique constraint
            raise RuntimeError("pulse deduplication lookup failed")
        return int(row["id"])


def list_pulses(
    *,
    db_path: Path,
    after_id: int = 0,
    board: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    cursor = max(0, int(after_id))
    batch_size = max(1, min(1000, int(limit)))
    with _connect(db_path) as conn:
        if cursor == 0:
            if board is None:
                rows = conn.execute(
                    """
                    SELECT id, source_task_id, target_task_id, board, created_at
                    FROM communication_pulses
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (batch_size,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, source_task_id, target_task_id, board, created_at
                    FROM communication_pulses
                    WHERE board = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (board, batch_size),
                ).fetchall()
            rows = list(reversed(rows))
        elif board is None:
            rows = conn.execute(
                """
                SELECT id, source_task_id, target_task_id, board, created_at
                FROM communication_pulses
                WHERE id > ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (cursor, batch_size),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, source_task_id, target_task_id, board, created_at
                FROM communication_pulses
                WHERE id > ? AND board = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (cursor, board, batch_size),
            ).fetchall()
    return [dict(row) for row in rows]
