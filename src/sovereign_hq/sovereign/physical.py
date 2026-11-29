"""Physical AI: a reefer unit's sensors, its edge controller and the safety interlock.

Sensors report raw electrical values (ohms, volts, amps). We turn them into a validated
PhysicalState. The agent sends commands for the compressor; the edge controller on the truck
applies them, unless the interlock says no: the hardware's limits always beat the AI.
"""

import math
import random
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

Mode = Literal["off", "low", "high"]
R0, T0, BETA = 10_000.0, 298.15, 3950.0  # a 10 kΩ NTC thermistor, Beta 3950
COOLING = {"off": 0.0, "low": 0.3, "high": 0.6}  # °C removed per simulated minute
AMPS = {"off": 0.4, "low": 6.0, "high": 12.0}


def topic(unit: str, kind: str) -> str:
    return f"caravan/reefer/{unit}/{kind}"


def thermistor_to_celsius(ohms: float) -> float:
    """The Beta equation: an NTC thermistor's resistance falls as it warms up."""
    return 1 / (1 / T0 + math.log(ohms / R0) / BETA) - 273.15


def celsius_to_thermistor(celsius: float) -> float:
    return R0 * math.exp(BETA * (1 / (celsius + 273.15) - 1 / T0))


class PhysicalState(BaseModel):
    """What the sensors mean, with limits a real sensor can't go beyond."""

    unit: str
    minute: int = Field(ge=0)
    temperature_c: float = Field(ge=-40, le=60)
    door_open: bool
    supply_volts: float = Field(ge=18, le=32)  # a truck's 24 V system
    compressor_amps: float = Field(ge=0, le=40)
    compressor_mode: Mode


def from_raw(raw: dict) -> PhysicalState:
    """Map raw electrical signals to a PhysicalState (raises ValidationError for a broken one)."""
    ohms = raw["thermistor_ohm"]
    temperature = thermistor_to_celsius(ohms) if ohms > 0 else float("nan")
    return PhysicalState(
        unit=raw["unit"],
        minute=raw["minute"],
        temperature_c=round(temperature, 2),
        door_open=raw["door_volts"] > 2.5,  # the door switch closes a 5 V circuit
        supply_volts=raw["supply_volts"],
        compressor_amps=raw["compressor_amps"],
        compressor_mode=raw["compressor_mode"],
    )


class Command(BaseModel):
    unit: str
    compressor: Mode
    issued_by: str
    reason: str


def decide(state: PhysicalState, low: float = 3.5, high: float = 6.5) -> Mode:
    """The reefer agent's rule: aim for 2–8 °C, the band insulin needs."""
    if state.temperature_c >= high:
        return "high"
    if state.temperature_c <= low:
        return "off"
    return "low"


@dataclass
class Limits:
    min_c: float = 0.0
    max_c: float = 12.0
    max_amps: float = 18.0
    min_minutes_between_changes: int = 3  # switching too often wears a compressor out


@dataclass
class Decision:
    mode: Mode
    accepted: bool
    reason: str
    tripped: bool


class EdgeController:
    """The truck's own controller. Its interlock overrides any command, from any agent."""

    def __init__(self, limits: Limits) -> None:
        self.limits = limits
        self.mode: Mode = "off"
        self.changed_at = -10**6
        self.tripped = False

    def _set(self, mode: Mode, minute: int) -> None:
        if mode != self.mode:
            self.mode, self.changed_at = mode, minute

    def interlock(self, state: PhysicalState) -> str:
        """Checked on every reading. Returns why it acted, or ""."""
        if state.compressor_amps > self.limits.max_amps and not self.tripped:
            self.tripped = True
            self._set("off", state.minute)
            return f"overcurrent {state.compressor_amps:.1f} A: compressor locked off"
        if self.tripped:
            return ""
        if state.temperature_c > self.limits.max_c and self.mode != "high":
            self._set("high", state.minute)
            return f"too warm ({state.temperature_c:.1f} °C): forced high cooling"
        if state.temperature_c < self.limits.min_c and self.mode != "off":
            self._set("off", state.minute)
            return f"too cold ({state.temperature_c:.1f} °C): forced off"
        return ""

    def apply(self, command: Command, minute: int) -> Decision:
        if self.tripped:
            return Decision(self.mode, False, "tripped: needs a manual reset", True)
        if command.compressor == self.mode:
            return Decision(self.mode, True, "already in that mode", False)
        waited = minute - self.changed_at
        if waited < self.limits.min_minutes_between_changes:
            reason = f"short-cycle guard: only {waited} min since the last change"
            return Decision(self.mode, False, reason, False)
        self._set(command.compressor, minute)
        return Decision(self.mode, True, command.reason, False)


class ReeferSim:
    """A reefer box in the sun: heat leaks in, the compressor takes it out, sensors are noisy."""

    def __init__(self, unit: str, seed: int = 7, start_c: float = 9.0, ambient_c: float = 35.0):
        self.unit, self.temperature, self.ambient = unit, start_c, ambient_c
        self.random = random.Random(seed)
        self.minute = 0

    def step(self, mode: Mode, overcurrent: bool = False) -> dict:
        self.minute += 1
        door_open = self.random.random() < 0.03
        leak = (self.ambient - self.temperature) * 0.01 + (0.4 if door_open else 0.0)
        self.temperature += leak - COOLING[mode] + self.random.gauss(0, 0.05)
        amps = 22.0 if overcurrent and mode != "off" else AMPS[mode]
        return {
            "unit": self.unit,
            "minute": self.minute,
            "thermistor_ohm": round(celsius_to_thermistor(self.temperature), 1),
            "door_volts": 5.0 if door_open else 0.0,
            "supply_volts": round(24.0 + self.random.gauss(0, 0.2), 2),
            "compressor_amps": round(max(0.0, amps + self.random.gauss(0, 0.2)), 2),
            "compressor_mode": mode,
        }
