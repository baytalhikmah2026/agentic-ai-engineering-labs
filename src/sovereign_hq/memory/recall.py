"""Recall memory: every message of every thread in Redis, searchable by its words."""

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import redis
from pydantic import BaseModel, Field
from redis.commands.search.field import NumericField, TagField, TextField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from sovereign_hq.agent.tools import Tool

INDEX = "shq-recall"
PREFIX = "shq:recall:"
DAY = 86_400
# Words that appear in almost every question and would only blur the search.
STOP_WORDS = {
    "about", "and", "are", "can", "could", "did", "does", "for", "have", "please", "said",
    "say", "tell", "that", "the", "this", "was", "what", "when", "which", "who", "with", "you",
}
# A message with an ID, an amount or a date carries business facts.
FACT = re.compile(r"[A-Z]{3}-\d+|\d")


@dataclass(frozen=True)
class Recalled:
    thread_id: str
    seq: int
    role: str
    content: str
    ts: float

    @property
    def day(self) -> str:
        return datetime.fromtimestamp(self.ts, UTC).date().isoformat()


def search_terms(text: str) -> str:
    """Turn free text into a safe search: words of 3 or more letters or digits, any may match."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", text)]
    return "|".join(dict.fromkeys(w for w in words if w not in STOP_WORDS))


class RecallMemory:
    """Saves messages as Redis hashes and finds them again with the Redis Query Engine."""

    def __init__(self, url: str, ttl_days: int) -> None:
        self.client = redis.Redis.from_url(url, decode_responses=True, protocol=2)
        self.ttl = ttl_days * DAY
        self._index_ready = False

    def ensure_index(self) -> None:
        """Create the search index once; Redis then indexes every matching key by itself."""
        if self._index_ready:
            return
        try:
            self.client.ft(INDEX).info()
        except ResponseError:
            self.client.ft(INDEX).create_index(
                [
                    TextField("content"),
                    TagField("user_id"),
                    TagField("thread_id"),
                    TagField("role"),
                    NumericField("ts", sortable=True),
                ],
                definition=IndexDefinition(prefix=[PREFIX], index_type=IndexType.HASH),
            )
        self._index_ready = True

    def ttl_for(self, content: str) -> int:
        """Semantic TTL: messages with business facts live the full time, small talk one day."""
        if FACT.search(content) or len(content) >= 80:
            return self.ttl
        return DAY

    def save(
        self, user_id: str, thread_id: str, seq: int, role: str, content: str, ts: float
    ) -> str:
        """Store one message; it disappears by itself when its time to live has passed."""
        self.ensure_index()
        key = f"{PREFIX}{thread_id}:{seq}"
        self.client.hset(
            key,
            mapping={
                "user_id": user_id,
                "thread_id": thread_id,
                "seq": seq,
                "role": role,
                "content": content,
                "ts": ts,
            },
        )
        left = int(ts + self.ttl_for(content) - time.time())
        self.client.expire(key, max(left, 1))
        return key

    def search(self, user_id: str, text: str, limit: int = 5) -> list[Recalled]:
        """The best-matching messages of one user, most relevant first."""
        terms = search_terms(text)
        if not terms:
            return []
        self.ensure_index()
        query = Query(f"@user_id:{{{user_id}}} ({terms})").paging(0, limit)
        found = self.client.ft(INDEX).search(query)
        return [
            Recalled(doc.thread_id, int(doc.seq), doc.role, doc.content, float(doc.ts))
            for doc in found.docs
        ]

    def older_than(self, cutoff: float, limit: int = 1000) -> list[tuple[str, dict[str, Any]]]:
        """Messages of all users written before cutoff, with their Redis keys."""
        self.ensure_index()
        query = Query(f"@ts:[-inf ({cutoff}]").paging(0, limit)
        found = self.client.ft(INDEX).search(query)
        return [
            (
                doc.id,
                {
                    "user_id": doc.user_id,
                    "thread_id": doc.thread_id,
                    "seq": int(doc.seq),
                    "role": doc.role,
                    "content": doc.content,
                    "ts": float(doc.ts),
                },
            )
            for doc in found.docs
        ]

    def delete(self, keys: list[str]) -> None:
        """Remove messages from Redis (after they were archived)."""
        if keys:
            self.client.delete(*keys)


class HistorySearchArgs(BaseModel):
    query: str = Field(min_length=3, description="words to look for, such as SHP-1003 vaccines")


def build_recall_tools(recall: RecallMemory, user_id: str) -> dict[str, Tool]:
    """The tool that lets an agent search everything this user said in earlier threads."""

    def search_history(args: HistorySearchArgs) -> str:
        try:
            hits = recall.search(user_id, args.query)
        except RedisConnectionError:
            return "Error: recall memory (Redis) is not reachable."
        if not hits:
            return f"No earlier messages of {user_id} match {args.query!r}."
        return "\n".join(
            f"[{hit.day} {hit.thread_id} #{hit.seq} {hit.role}] {hit.content[:300]}" for hit in hits
        )

    tool = Tool(
        "search_history",
        "Search what this user and the agents said in recent conversations (last week).",
        HistorySearchArgs,
        search_history,
    )
    return {tool.name: tool}
