"""Sampling settings: how much randomness the model may use when it picks each word."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PresetName = Literal["logic", "balanced", "creative"]


class SamplingProfile(BaseModel):
    """Temperature, top-p and an optional seed, checked for valid ranges."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    temperature: float = Field(ge=0, le=2)
    top_p: float = Field(gt=0, le=1)
    seed: int | None = None

    def to_options(self) -> dict[str, float | int]:
        options: dict[str, float | int] = {"temperature": self.temperature, "top_p": self.top_p}
        if self.seed is not None:
            options["seed"] = self.seed
        return options


PRESETS: dict[PresetName, SamplingProfile] = {
    "logic": SamplingProfile(temperature=0.0, top_p=0.1, seed=42),
    "balanced": SamplingProfile(temperature=0.7, top_p=0.9),
    "creative": SamplingProfile(temperature=1.1, top_p=0.95),
}
