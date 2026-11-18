"""Archival memory: old messages move from Redis into compressed Parquet files, read by DuckDB."""

import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel, Field

from sovereign_hq.agent.tools import Tool
from sovereign_hq.core.ids import new_id
from sovereign_hq.memory.recall import DAY, RecallMemory

FIELDS = ("user_id", "thread_id", "seq", "role", "content", "ts")
COLUMNS = (
    "user_id VARCHAR, thread_id VARCHAR, seq INTEGER, role VARCHAR, content VARCHAR, ts DOUBLE"
)
SEARCH = """
SELECT thread_id, seq, role, content, ts,
       (length(lower(content)) - length(replace(lower(content), $word, ''))) // length($word)
           AS hits,
       hits * 100.0 / (length(content) - length(replace(content, ' ', '')) + 1) AS density
FROM read_parquet('{files}')
WHERE user_id = $user AND ts >= $start AND ts < $end AND contains(lower(content), $word)
ORDER BY density DESC, ts DESC
LIMIT $limit
"""


def day_start(day: date) -> float:
    """Midnight UTC at the start of a day, in seconds since 1970."""
    return datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()


class ArchiveMemory:
    """Cold storage: one Parquet file per archiving run, all searched together."""

    def __init__(self, archive_dir: Path) -> None:
        self.folder = archive_dir / "messages"

    def write(self, rows: list[dict[str, Any]]) -> Path | None:
        """Save a batch of messages as a new, compressed Parquet file."""
        if not rows:
            return None
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{new_id('batch')}.parquet"
        target = path.as_posix().replace("'", "''")
        with duckdb.connect() as con:
            con.execute(f"CREATE TABLE batch ({COLUMNS})")
            con.executemany(
                "INSERT INTO batch VALUES (?, ?, ?, ?, ?, ?)",
                [tuple(row[name] for name in FIELDS) for row in rows],
            )
            con.execute(f"COPY batch TO '{target}' (FORMAT parquet, COMPRESSION zstd)")
        return path

    def search(
        self,
        user_id: str,
        keyword: str,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Messages of one user that contain the keyword, densest first, inside a date range."""
        if not any(self.folder.glob("*.parquet")):
            return []
        files = (self.folder / "*.parquet").as_posix().replace("'", "''")
        params = {
            "word": keyword.strip().lower(),
            "user": user_id,
            "start": day_start(date_from) if date_from else 0.0,
            "end": day_start(date_to) + DAY if date_to else time.time() + DAY,
            "limit": limit,
        }
        with duckdb.connect() as con:
            cursor = con.execute(SEARCH.format(files=files), params)
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def move_to_archive(
    recall: RecallMemory, archive: ArchiveMemory, older_than_days: int
) -> tuple[int, Path | None]:
    """Data tiering: copy old messages from Redis (hot) to Parquet (cold), then free Redis."""
    cutoff = time.time() - older_than_days * DAY
    old = recall.older_than(cutoff)
    path = archive.write([fields for _, fields in old])
    recall.delete([key for key, _ in old])
    return len(old), path


class ArchiveSearchArgs(BaseModel):
    keyword: str = Field(min_length=3, description="one word to look for, such as vaccine")
    date_from: date | None = Field(default=None, description="first day, YYYY-MM-DD, or null")
    date_to: date | None = Field(default=None, description="last day, YYYY-MM-DD, or null")


def build_archive_tools(archive: ArchiveMemory, user_id: str) -> dict[str, Tool]:
    """The tool that lets an agent look into this user's archived (older) conversations."""

    def search_archive(args: ArchiveSearchArgs) -> str:
        hits = archive.search(user_id, args.keyword, args.date_from, args.date_to)
        if not hits:
            return f"No archived messages of {user_id} contain {args.keyword!r}."
        return "\n".join(
            f"[{datetime.fromtimestamp(hit['ts'], UTC).date()} {hit['thread_id']} #{hit['seq']}"
            f" {hit['role']}] {hit['content'][:300]}"
            for hit in hits
        )

    tool = Tool(
        "search_archive",
        "Search this user's archived conversations (older than a week) for one keyword.",
        ArchiveSearchArgs,
        search_archive,
    )
    return {tool.name: tool}
