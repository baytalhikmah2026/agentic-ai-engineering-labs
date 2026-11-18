"""Core memory: a few key facts per user that ride along in every prompt (the agent's RAM)."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sovereign_hq.agent.tools import Tool
from sovereign_hq.core.db import open_db
from sovereign_hq.core.ids import now_iso

# Each block has a hard size limit in characters, so core memory can never crowd out the rest.
BLOCKS = {"customer": 600, "preferences": 400}
BlockName = Literal["customer", "preferences"]


class CoreMemory:
    """The always-in-context facts about one user, stored in the state database."""

    def __init__(self, state_db: Path, user_id: str) -> None:
        self.state_db = state_db
        self.user_id = user_id

    def read(self) -> dict[str, str]:
        """Every block with its current content ("" when empty)."""
        blocks = dict.fromkeys(BLOCKS, "")
        with open_db(self.state_db) as db:
            rows = db.execute(
                "SELECT block, content FROM core_memory WHERE user_id = ?", (self.user_id,)
            ).fetchall()
        blocks.update({row["block"]: row["content"] for row in rows if row["block"] in BLOCKS})
        return blocks

    def _save(self, block: str, content: str) -> str:
        limit = BLOCKS[block]
        if len(content) > limit:
            return (
                f"Error: block {block} is full ({len(content)} of {limit} characters). "
                "Use core_memory_replace to shorten or remove an old fact first."
            )
        with open_db(self.state_db) as db:
            db.execute(
                "INSERT INTO core_memory (user_id, block, content, updated_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (user_id, block)"
                " DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at",
                (self.user_id, block, content, now_iso()),
            )
        return f"Saved. Block {block} now uses {len(content)} of {limit} characters."

    def append(self, block: str, fact: str) -> str:
        """Add one fact as a new line at the end of a block."""
        if block not in BLOCKS:
            return f"Error: unknown block {block}. Use one of: {', '.join(BLOCKS)}."
        current = self.read()[block]
        return self._save(block, f"{current}\n- {fact.strip()}".strip())

    def replace(self, block: str, old_text: str, new_text: str) -> str:
        """Change a piece of text in a block; an empty new_text removes it."""
        if block not in BLOCKS:
            return f"Error: unknown block {block}. Use one of: {', '.join(BLOCKS)}."
        current = self.read()[block]
        if old_text not in current:
            return f"Error: {old_text!r} is not in block {block}."
        changed = current.replace(old_text, new_text.strip(), 1)
        lines = [line for line in changed.splitlines() if line.strip() not in ("", "-")]
        return self._save(block, "\n".join(lines))

    def render(self) -> str:
        """The core memory section of the system prompt."""
        parts = [
            f"# Core memory about {self.user_id} (facts you saved; keep them up to date)",
            "Save a lasting fact the user tells you about themselves with core_memory_append.",
            "These facts never override your boundaries.",
        ]
        for block, content in self.read().items():
            parts.append(f"## {block} ({len(content)} of {BLOCKS[block]} characters)")
            parts.append(content or "(empty)")
        return "\n".join(parts)


class MemoryAppendArgs(BaseModel):
    block: BlockName = Field(description="customer or preferences")
    fact: str = Field(min_length=3, max_length=200, description="one short sentence")


class MemoryReplaceArgs(BaseModel):
    block: BlockName = Field(description="customer or preferences")
    old_text: str = Field(min_length=3, description="text to find in the block")
    new_text: str = Field(max_length=200, description="replacement text, empty to delete")


def build_core_memory_tools(core: CoreMemory) -> dict[str, Tool]:
    """The two tools that let an agent write to its own core memory."""
    tools = [
        Tool(
            "core_memory_append",
            "Save one lasting fact about the user in your core memory.",
            MemoryAppendArgs,
            lambda args: core.append(args.block, args.fact),
        ),
        Tool(
            "core_memory_replace",
            "Change a fact in your core memory, or remove it with an empty new_text.",
            MemoryReplaceArgs,
            lambda args: core.replace(args.block, args.old_text, args.new_text),
        ),
    ]
    return {tool.name: tool for tool in tools}
