"""Output schemas: the exact shapes the model's replies must have."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AgentStep(BaseModel):
    """One step of the ReAct loop: a thought plus either a tool action or the final answer."""

    model_config = ConfigDict(extra="forbid")

    thought: str = Field(min_length=1, description="what you should do next")
    action: str | None = Field(description="tool name, or null when you give the final answer")
    action_input: dict[str, Any] = Field(description="tool input, {} when there is no action")
    final_answer: str | None = Field(description="answer for the user, or null while using tools")

    @field_validator("action", "final_answer", mode="before")
    @classmethod
    def empty_text_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def exactly_one_move(self) -> "AgentStep":
        if (self.action is None) == (self.final_answer is None):
            raise ValueError("give either an action or a final_answer, not both and not neither")
        return self


class ShipmentBrief(BaseModel):
    """A short, machine-readable status report on one shipment."""

    model_config = ConfigDict(extra="forbid")

    shipment_id: str = Field(pattern=r"^SHP-\d{4}$")
    route: str = Field(description="origin city to destination city")
    cargo: str
    needs_cooling: bool
    status: Literal["in_transit", "awaiting_carrier", "customs_hold", "delivered"]
    risk_level: Literal["low", "medium", "high"]
    next_action: str = Field(max_length=200, description="one sentence for the dispatcher")
