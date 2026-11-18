"""The digital blackboard: shared notes in Redis, one section per team, with live alerts."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass

import redis
from pydantic import BaseModel, Field
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import WatchError

from sovereign_hq.agent.profiles import AgentProfile
from sovereign_hq.agent.tools import Tool
from sovereign_hq.core.ids import now_iso

PREFIX = "shq:bb:"
CHANNEL = "shq:bb:events"


class WriteConflict(RuntimeError):
    """Someone changed the note since you read it."""


@dataclass(frozen=True)
class Note:
    namespace: str
    key: str
    value: str
    author: str
    version: int
    updated_at: str


class Blackboard:
    """Notes as Redis hashes under shq:bb:<namespace>:<key>; every write is announced."""

    def __init__(self, url: str) -> None:
        self.client = redis.Redis.from_url(url, decode_responses=True, protocol=2)

    def write(
        self,
        namespace: str,
        key: str,
        value: str,
        author: str,
        own_namespace: str,
        expected_version: int | None = None,
    ) -> Note:
        """Write a note in your own section; with expected_version, refuse a stale update."""
        if namespace != own_namespace:
            raise PermissionError(f"{author} may write only in {own_namespace}, not {namespace}.")
        redis_key = f"{PREFIX}{namespace}:{key}"
        with self.client.pipeline() as pipe:
            try:
                pipe.watch(redis_key)
                current = int(pipe.hget(redis_key, "version") or 0)
                if expected_version is not None and current != expected_version:
                    raise WriteConflict(
                        f"{namespace}/{key} is at version {current}, not {expected_version}."
                    )
                note = Note(namespace, key, value, author, current + 1, now_iso())
                pipe.multi()
                fields = {k: v for k, v in asdict(note).items() if k not in ("namespace", "key")}
                pipe.hset(redis_key, mapping=fields)
                pipe.publish(CHANNEL, json.dumps(asdict(note)))
                pipe.execute()
            except WatchError:
                raise WriteConflict(f"{namespace}/{key} changed while you were writing.") from None
        return note

    def read(self, namespace: str | None = None) -> list[Note]:
        """All notes of one section (or of every section), sorted by section and key."""
        notes = []
        for redis_key in self.client.scan_iter(f"{PREFIX}{namespace or '*'}:*"):
            _, _, section, key = redis_key.split(":", 3)
            data = self.client.hgetall(redis_key)
            notes.append(
                Note(
                    section,
                    key,
                    data["value"],
                    data["author"],
                    int(data["version"]),
                    data["updated_at"],
                )
            )
        return sorted(notes, key=lambda note: (note.namespace, note.key))

    def watch(self, on_note: Callable[[Note], None]) -> None:
        """Reactive trigger: call on_note the moment anyone writes a note (until Ctrl+C)."""
        pubsub = self.client.pubsub()
        pubsub.subscribe(CHANNEL)
        for message in pubsub.listen():
            if message["type"] == "message":
                on_note(Note(**json.loads(message["data"])))


class PostArgs(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{2,40}$", description="note name, such as SHP-1003")
    value: str = Field(min_length=3, max_length=500, description="the note, one or two sentences")


class ReadArgs(BaseModel):
    namespace: str = Field(pattern=r"^[a-z_]{2,20}$", description="section, such as dispatch")


def build_blackboard_tools(board: Blackboard, profile: AgentProfile | None) -> dict[str, Tool]:
    """Tools to read any section of the blackboard and to write in the agent's own section."""

    def post_note(args: PostArgs) -> str:
        if profile is None or not profile.namespace:
            return "Error: you have no section on the blackboard."
        try:
            note = board.write(
                profile.namespace, args.key, args.value, profile.name, profile.namespace
            )
        except (WriteConflict, RedisConnectionError) as error:
            return f"Error: {error}"
        return f"Posted {note.namespace}/{note.key} (version {note.version})."

    def read_board(args: ReadArgs) -> str:
        try:
            notes = board.read(args.namespace)
        except RedisConnectionError:
            return "Error: the blackboard (Redis) is not reachable."
        if not notes:
            return f"The {args.namespace} section of the blackboard is empty."
        return "\n".join(
            f"{note.namespace}/{note.key} v{note.version} by {note.author}: {note.value}"
            for note in notes
        )

    tools = [
        Tool("post_note", "Post a note in your own blackboard section.", PostArgs, post_note),
        Tool("read_board", "Read one section of the team blackboard.", ReadArgs, read_board),
    ]
    return {tool.name: tool for tool in tools}
