"""Archival memory in Parquet files: keyword density ranking and date ranges."""

import time
from datetime import UTC, datetime

from sovereign_hq.memory.archive import ArchiveMemory
from sovereign_hq.memory.recall import DAY


def row(user_id: str, seq: int, content: str, ts: float) -> dict:
    return {
        "user_id": user_id,
        "thread_id": "thr-test0001",
        "seq": seq,
        "role": "user",
        "content": content,
        "ts": ts,
    }


def test_archive_ranks_by_keyword_density_and_filters_dates(tmp_path):
    archive = ArchiveMemory(tmp_path)
    now = time.time()
    archive.write(
        [
            row("anna", 1, "vaccine vaccine vaccine delay", now - 20 * DAY),
            row("anna", 2, "one vaccine in a long sentence about many other words", now - 10 * DAY),
            row("bilal", 1, "vaccine", now - 10 * DAY),
        ]
    )
    assert [hit["seq"] for hit in archive.search("anna", "Vaccine")] == [1, 2]
    since = datetime.fromtimestamp(now - 15 * DAY, UTC).date()
    assert [hit["seq"] for hit in archive.search("anna", "vaccine", date_from=since)] == [2]


def test_empty_archive_finds_nothing(tmp_path):
    assert ArchiveMemory(tmp_path).search("anna", "vaccine") == []
