"""UX negotiation: agree on how to talk (text, image, audio) and shape answers for the reader.

The client tells the agent which formats it can show (accepted output modes). The agent measures
how dense its answer is (a simple cognitive-load score) and picks the best format the client
accepts: a short sentence, a table for a person, or JSON for a machine. When the agent needs a
different kind of input, such as a photo, it asks for a modal shift; the client's preference guard
decides whether to answer it, so accessibility and Do Not Disturb settings always come first.
"""

import io
import struct
import wave
from typing import Any, Literal

from a2a.helpers import new_data_part, new_text_part
from a2a.types import Part
from pydantic import BaseModel

CLAIMS_EXT = "https://caravan.example/a2a/ext/claims/v1"
DENSE = 6  # above this many values, a table or JSON beats a sentence


class ModalShift(BaseModel):
    """An agent's request to continue the same conversation in another format."""

    kind: Literal["modal-shift"] = "modal-shift"
    to: list[str]
    reason: str


class UserPrefs(BaseModel):
    """What the person behind the client wants."""

    accessible: bool = False  # uses a screen reader: plain text only, no tables
    machine: bool = False  # another program reads the answers: JSON
    do_not_disturb: bool = False  # never interrupt the user with requests for more input
    allow_inputs: list[str] = ["image/png", "audio/wav"]

    def accepted_modes(self) -> list[str]:
        if self.machine:
            return ["application/json"]
        if self.accessible:
            return ["text/plain"]
        return ["text/markdown", "text/plain"]


def cognitive_load(data: Any) -> int:
    """How many separate values a reader has to take in."""
    if isinstance(data, dict):
        return sum(cognitive_load(value) for value in data.values())
    if isinstance(data, list):
        return sum(cognitive_load(value) for value in data)
    return 1


def label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def to_markdown(data: dict[str, Any]) -> str:
    rows = [f"| {label(key)} | {value} |" for key, value in data.items()]
    return "\n".join(["| Item | Value |", "|---|---|", *rows])


def to_plain(data: dict[str, Any]) -> str:
    """Short sentences a screen reader reads well: no tables, no symbols."""
    return " ".join(f"{label(key)}: {value}." for key, value in data.items())


def render(data: dict[str, Any], accepted: list[str]) -> Part:
    """The best format for this answer among those the client accepts (all, if it named none)."""
    dense = cognitive_load(data) > DENSE
    preference = (
        ["text/markdown", "application/json", "text/plain"]
        if dense
        else ["text/plain", "text/markdown", "application/json"]
    )
    mode = next((m for m in preference if not accepted or m in accepted), "text/plain")
    if mode == "application/json":
        return new_data_part(data, media_type="application/json")
    if mode == "text/markdown":
        return new_text_part(to_markdown(data), media_type="text/markdown")
    return new_text_part(to_plain(data), media_type="text/plain")


def shift_answer(prefs: UserPrefs, shift: ModalShift) -> str | None:
    """The preference guard: which requested format we may send, or None to stay as we are."""
    if prefs.do_not_disturb:
        return None
    return next((mode for mode in shift.to if mode in prefs.allow_inputs), None)


def png_size(data: bytes) -> tuple[int, int]:
    """Width and height from a PNG's header (bytes 16-24 of the IHDR chunk)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG image")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as audio:
        return round(audio.getnframes() / audio.getframerate(), 1)
