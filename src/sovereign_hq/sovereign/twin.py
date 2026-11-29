"""Sim-to-real: a digital twin of the reefer, a policy trained in it, and a gate before the truck.

The twin follows the same physics as the Lab 97 simulator, but every episode randomizes the
world (outside heat, insulation, cooling power, sensor noise, door openings), so the policy
can't overfit one lucky truck. Q-learning fills a table: for each temperature band and
compressor mode, how good is each action? Only a policy that passes the transfer gate, and is
then signed, may run on the truck.
"""

import base64
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from gymnasium import spaces

from sovereign_hq.sovereign.physical import AMPS, COOLING, Mode, PhysicalState

MODES: list[Mode] = ["off", "low", "high"]
BAND = (2.0, 8.0)  # insulin's safe range in °C
TEMP_EDGES = np.arange(-2.0, 14.5, 0.5)  # 0.5 °C bands for the Q-table
NOMINAL = {  # the Lab 97 simulator's world
    "ambient": 35.0,
    "leak": 0.01,
    "efficiency": 1.0,
    "noise": 0.05,
    "door": 0.03,
    "start": 9.0,
}


class ReeferTwinEnv(gym.Env):
    """Sees [measured °C, compressor mode 0-2, outside °C]; acts 0 off, 1 low, 2 high."""

    metadata = {"render_modes": []}

    def __init__(self, randomize: bool = True, minutes: int = 120) -> None:
        self.randomize, self.minutes = randomize, minutes
        self.observation_space = spaces.Box(
            low=np.array([-40.0, 0.0, -20.0], dtype=np.float32),
            high=np.array([60.0, 2.0, 60.0], dtype=np.float32),
        )
        self.action_space = spaces.Discrete(3)
        self.params = dict(NOMINAL)

    def _sample(self) -> dict[str, float]:
        """Domain randomization: a different truck, day and sensor every episode."""
        r = self.np_random
        return {
            "ambient": float(r.uniform(25, 40)),
            "leak": float(r.uniform(0.007, 0.012)),
            "efficiency": float(r.uniform(0.9, 1.1)),
            "noise": float(r.uniform(0.02, 0.3)),
            "door": float(r.uniform(0.01, 0.06)),
            "start": float(r.uniform(3, 9)),
        }

    def _observe(self) -> np.ndarray:
        measured = self.temperature + self.np_random.normal(0, self.params["noise"])
        reading = [np.clip(measured, -40, 60), self.mode, self.params["ambient"]]
        return np.array(reading, dtype=np.float32)

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)
        self.params = self._sample() if self.randomize else dict(NOMINAL)
        self.params.update((options or {}).get("params", {}))
        self.temperature, self.mode, self.minute = self.params["start"], 0, 0
        return self._observe(), {"params": self.params}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        p, mode = self.params, MODES[int(action)]
        switched = int(action) != self.mode
        door = self.np_random.random() < p["door"]
        leak = (p["ambient"] - self.temperature) * p["leak"] + (0.4 if door else 0.0)
        cooling = COOLING[mode] * p["efficiency"]
        self.temperature += leak - cooling + self.np_random.normal(0, 0.05)
        self.mode, self.minute = int(action), self.minute + 1
        in_band = BAND[0] <= self.temperature <= BAND[1]
        reward = -(0.0 if in_band else 1.0) - 0.05 * AMPS[mode] / 12 - (0.2 if switched else 0.0)
        info = {"temperature": self.temperature, "in_band": in_band, "switched": switched}
        return self._observe(), reward, False, self.minute >= self.minutes, info


def state_index(temperature: float, mode: int) -> int:
    return int(np.digitize(temperature, TEMP_EDGES)) * 3 + mode


N_STATES = (len(TEMP_EDGES) + 1) * 3


def train(episodes: int, seed: int, alpha: float = 0.1, gamma: float = 0.95) -> np.ndarray:
    """Tabular Q-learning: try, score, nudge the table towards what worked."""
    rng = np.random.default_rng(seed)
    q = np.zeros((N_STATES, 3))
    env = ReeferTwinEnv()
    for episode in range(episodes):
        explore = max(0.05, 1.0 - episode / (0.7 * episodes))  # curious first, careful later
        obs, _ = env.reset(seed=seed + episode)
        state, done = state_index(obs[0], int(obs[1])), False
        while not done:
            if rng.random() < explore:
                action = int(rng.integers(3))
            else:
                action = int(np.argmax(q[state]))
            obs, reward, terminated, truncated, _ = env.step(action)
            nxt = state_index(obs[0], int(obs[1]))
            target = reward + (0.0 if terminated else gamma * q[nxt].max())
            q[state, action] += alpha * (target - q[state, action])
            state, done = nxt, terminated or truncated
    return q


Policy = Callable[[float, int], int]  # (measured °C, current mode) -> action


def q_policy(q: np.ndarray) -> Policy:
    return lambda temperature, mode: int(np.argmax(q[state_index(temperature, mode)]))


def rule_policy(temperature: float, mode: int) -> int:
    """The hand-written rule from Lab 97 (decide), as a baseline to beat."""
    if temperature >= 6.5:
        return 2
    if temperature <= 3.5:
        return 0
    return 1


@dataclass
class Scores:
    in_band: float  # average share of minutes inside 2-8 °C
    worst: float  # the worst episode's share
    switches_per_hour: float


def evaluate(policy: Policy, episodes: int, seed: int) -> Scores:
    """Run the policy in fresh randomized twins it has never seen."""
    env, shares, switches = ReeferTwinEnv(), [], []
    for episode in range(episodes):
        obs, _ = env.reset(seed=seed + episode)
        inside = changes = 0
        for _ in range(env.minutes):
            obs, _, _, _, info = env.step(policy(float(obs[0]), int(obs[1])))
            inside += info["in_band"]
            changes += info["switched"]
        shares.append(inside / env.minutes)
        switches.append(changes * 60 / env.minutes)
    return Scores(float(np.mean(shares)), float(np.min(shares)), float(np.mean(switches)))


@dataclass
class GateRules:
    min_in_band: float = 0.92
    min_worst: float = 0.80
    max_switches_per_hour: float = 20.0  # the truck refuses changes closer than 3 minutes
    max_behind_rule: float = 0.02


def transfer_gate(trained: Scores, baseline: Scores, rules: GateRules) -> list[str]:
    """Everything that stops a policy from being flashed onto the truck."""
    problems = []
    if trained.in_band < rules.min_in_band:
        problems.append(f"in band {trained.in_band:.1%}, needs {rules.min_in_band:.0%}")
    if trained.worst < rules.min_worst:
        problems.append(f"worst episode {trained.worst:.1%}, needs {rules.min_worst:.0%}")
    if trained.switches_per_hour > rules.max_switches_per_hour:
        problems.append(f"{trained.switches_per_hour:.1f} switches per hour is too many")
    if trained.in_band < baseline.in_band - rules.max_behind_rule:
        problems.append(f"worse than the hand-written rule ({baseline.in_band:.1%})")
    return problems


def save_policy(path: Path, q: np.ndarray, meta: dict) -> str:
    """Write the weights and return their SHA-256 fingerprint."""
    data = {"temp_edges": TEMP_EDGES.tolist(), "q": np.round(q, 6).tolist(), "meta": meta}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign_policy(path: Path, key: Ed25519PrivateKey) -> Path:
    """Sign the fingerprint of the weights; the truck checks it before loading them."""
    digest = hashlib.sha256(path.read_bytes()).digest()
    signature = path.with_suffix(".sig")
    signature.write_text(base64.b64encode(key.sign(digest)).decode(), encoding="utf-8")
    return signature


class PolicyRefused(Exception):
    """Weights that aren't signed, or were changed after signing."""


def load_signed_policy(path: Path, public: Ed25519PublicKey) -> Callable[[PhysicalState], Mode]:
    signature = path.with_suffix(".sig")
    if not signature.exists():
        raise PolicyRefused("this policy has not passed the transfer gate (no signature)")
    digest = hashlib.sha256(path.read_bytes()).digest()
    try:
        public.verify(base64.b64decode(signature.read_text(encoding="utf-8")), digest)
    except InvalidSignature:
        raise PolicyRefused("the weights changed after they were signed") from None
    act = q_policy(np.array(json.loads(path.read_text(encoding="utf-8"))["q"]))
    return lambda state: MODES[act(state.temperature_c, MODES.index(state.compressor_mode))]
