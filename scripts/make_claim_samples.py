"""Make two small sample files for a damage claim: a drawing of a damaged pallet and a voice note.

Only the standard library: the PNG is written byte by byte (header, pixel rows, checksum), and the
"voice note" is a three-second tone, standing in for a driver's recording.
Run: uv run python scripts/make_claim_samples.py
"""

import math
import struct
import wave
import zlib
from pathlib import Path

FOLDER = Path("data/seed/claims")
WIDTH, HEIGHT = 160, 120


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def pixel(x: int, y: int) -> bytes:
    """A wooden pallet on a grey floor, with a dark crack across one corner."""
    if abs((x - 110) - (y - 30)) < 3 and 100 < x < 150 and 20 < y < 70:
        return bytes((40, 25, 10))  # the crack
    if 20 <= x < 150 and 20 <= y < 100:
        return bytes((181, 132, 76)) if (y // 10) % 2 == 0 else bytes((160, 112, 60))
    return bytes((200, 200, 200))


def make_png() -> bytes:
    rows = b"".join(
        b"\x00" + b"".join(pixel(x, y) for x in range(WIDTH)) for y in range(HEIGHT)
    )
    header = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)  # 8-bit RGB
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def make_wav(path: Path, seconds: float = 3.0, rate: int = 8000) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        frames = (
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * n / rate)))
            for n in range(int(seconds * rate))
        )
        audio.writeframes(b"".join(frames))


if __name__ == "__main__":
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / "damaged-pallet.png").write_bytes(make_png())
    make_wav(FOLDER / "driver-note.wav")
    print(f"Wrote {FOLDER / 'damaged-pallet.png'} and {FOLDER / 'driver-note.wav'}")
