"""The toolbox: every tool of the headquarters, connected to its stores for one user."""

from sovereign_hq.agent.tools import Tool, build_tools
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.memory.archive import ArchiveMemory, build_archive_tools
from sovereign_hq.memory.core import CoreMemory, build_core_memory_tools
from sovereign_hq.memory.recall import RecallMemory, build_recall_tools


def build_toolbox(settings: Settings, user_id: str) -> dict[str, Tool]:
    """All tools an agent may be allowed to use; its personnel file picks from these."""
    tools = build_tools(SeedData(settings.data_dir), settings.state_db)
    tools |= build_core_memory_tools(CoreMemory(settings.state_db, user_id))
    recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
    tools |= build_recall_tools(recall, user_id)
    tools |= build_archive_tools(ArchiveMemory(settings.archive_dir), user_id)
    return tools
