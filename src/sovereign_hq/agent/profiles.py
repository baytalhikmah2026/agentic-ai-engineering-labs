"""Personnel files: who an agent is, what it works towards and where its job ends."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class AgentProfile(BaseModel):
    """The Persona-Goal-Boundary record of one agent, loaded from a YAML file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z_]*$")
    role: str = Field(min_length=3)
    persona: str = Field(min_length=10)
    goal: str = Field(min_length=10)
    allowed_tools: list[str] = Field(min_length=1)
    boundaries: list[str] = Field(default_factory=list)
    style: str = ""
    namespace: str = Field(default="", pattern=r"^([a-z_]{2,20})?$")


def load_profile(name: str, profiles_dir: Path) -> AgentProfile:
    """Read agents/profiles/<name>.yaml and validate it."""
    path = profiles_dir / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"No personnel file {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return AgentProfile.model_validate(data)


def list_profiles(profiles_dir: Path) -> list[AgentProfile]:
    """Load every personnel file in the folder, sorted by name."""
    return [load_profile(path.stem, profiles_dir) for path in sorted(profiles_dir.glob("*.yaml"))]
