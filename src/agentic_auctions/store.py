import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from pydantic import ValidationError

from .events import Event

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK(sequence >= 1),
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    event TEXT NOT NULL CHECK(json_valid(event)),
    kind TEXT GENERATED ALWAYS AS (json_extract(event, '$.data.kind')) VIRTUAL NOT NULL,
    PRIMARY KEY (run_id, sequence)
) WITHOUT ROWID;

CREATE UNIQUE INDEX IF NOT EXISTS receipt_ids
ON events(run_id, json_extract(event, '$.data.reference'));
CREATE UNIQUE INDEX IF NOT EXISTS authorization_ids
ON events(run_id, json_extract(event, '$.data.authorization')) WHERE kind = 'BidAccepted';
CREATE TRIGGER IF NOT EXISTS immutable_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS immutable_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS sequential_insert BEFORE INSERT ON events
WHEN NEW.sequence != (SELECT coalesce(max(sequence), 0) + 1 FROM events WHERE run_id = NEW.run_id)
BEGIN SELECT RAISE(ABORT, 'unexpected event sequence'); END;
"""


class EventStore:
    def __init__(self, connection: sqlite3.Connection):
        self._db = connection

    def append(self, run_id: str, start: int, events: Sequence[Event]) -> int:
        """Commit a whole batch or none; an exact retry at the same position is a no-op."""
        rows = [(run_id, i, event.model_dump_json()) for i, event in enumerate(events, start)]
        end = start + len(rows)
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            existing = self._db.execute(
                "SELECT run_id, sequence, event FROM events "
                "WHERE run_id = ? AND sequence >= ? AND sequence < ? ORDER BY sequence",
                (run_id, start, end),
            ).fetchall()
            if existing:
                if existing != rows:
                    raise ValueError(f"conflicting batch at sequence {start}")
            else:
                self._db.executemany(
                    "INSERT INTO events (run_id, sequence, event) VALUES (?, ?, ?)", rows
                )
        return end

    def read(self, run_id: str) -> Iterator[Event]:
        cursor = self._db.execute(
            "SELECT sequence, event FROM events WHERE run_id = ? ORDER BY sequence", (run_id,)
        )
        expected = 1
        for sequence, raw in cursor:
            if sequence != expected:
                raise ValueError(f"missing sequence {expected}; found {sequence}")
            try:
                yield Event.model_validate_json(raw, strict=True)
            except ValidationError as exc:
                raise ValueError(f"invalid event at sequence {sequence}: {exc}") from exc
            expected += 1
        if expected == 1:
            raise ValueError(f"run not found: {run_id}")


@contextmanager
def open_store(path: Path, *, readonly: bool = False) -> Iterator[EventStore]:
    if readonly:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    else:
        db = sqlite3.connect(path)
    try:
        if not readonly:
            db.executescript(_SCHEMA)
        yield EventStore(db)
    finally:
        db.close()
