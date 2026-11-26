"""UX negotiation: answers fit the reader, a claim waits for a photo, other formats are refused."""

import base64
import io
import struct
import wave
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from sovereign_hq.federation.card import sign_card
from sovereign_hq.federation.carrier import CarrierDesk, partner_card
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import load_partner
from sovereign_hq.federation.server import build_app
from sovereign_hq.federation.ux import (
    CLAIMS_EXT,
    ModalShift,
    UserPrefs,
    cognitive_load,
    png_size,
    render,
    shift_answer,
    wav_seconds,
)

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 160, 120) + bytes(17)


def test_answers_fit_the_reader_and_the_guard_respects_preferences():
    claim = {f"field_{n}": n for n in range(8)}
    assert cognitive_load(claim) == 8 and cognitive_load({"a": [1, 2], "b": "x"}) == 3
    assert render(claim, UserPrefs().accepted_modes()).media_type == "text/markdown"
    assert render(claim, UserPrefs(accessible=True).accepted_modes()).text.startswith("Field 0: 0.")
    assert render(claim, UserPrefs(machine=True).accepted_modes()).HasField("data")
    assert render({"status": "open"}, []).media_type == "text/plain"  # short: one sentence
    shift = ModalShift(to=["image/png"], reason="a photo")
    assert shift_answer(UserPrefs(), shift) == "image/png"
    assert shift_answer(UserPrefs(do_not_disturb=True), shift) is None
    assert shift_answer(UserPrefs(allow_inputs=["audio/wav"]), shift) is None
    sound = io.BytesIO()
    with wave.open(sound, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(bytes(2 * 8000 * 3))
    assert png_size(PNG) == (160, 120) and wav_seconds(sound.getvalue()) == 3.0


def message(parts: list[dict], **fields) -> dict:
    return {"messageId": uuid4().hex, "role": "ROLE_USER", "parts": parts, **fields}


def send(client: TestClient, msg: dict, modes: list[str]) -> dict:
    params = {"message": msg, "configuration": {"acceptedOutputModes": modes}}
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": params}
    return client.post("/a2a", json=body, headers={"A2A-Version": "1.0"}).json()


def test_a_claim_shifts_to_a_photo_and_keeps_what_was_said(tmp_path):
    gulf = load_partner(PARTNERS, "gulf-reefer")
    key = agent_key(tmp_path, gulf.partner_id)
    card = sign_card(partner_card(gulf), key, gulf.public_url)
    with TestClient(build_app(card, CarrierDesk(gulf, key), key.public_key())) as client:
        first = message(
            [{"text": "Crushed corner."}, {"data": {"contract_id": "ctr-1", "weight_kg": 420}}],
            extensions=[CLAIMS_EXT],
        )
        waiting = send(client, first, ["application/json"])["result"]["task"]
        assert waiting["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
        assert waiting["status"]["message"]["parts"][0]["data"]["kind"] == "modal-shift"
        photo = {"raw": base64.b64encode(PNG).decode(), "mediaType": "image/png"}
        follow = message(
            [photo], taskId=waiting["id"], contextId=waiting["contextId"], extensions=[CLAIMS_EXT]
        )
        done = send(client, follow, ["application/json"])["result"]["task"]
        assert done["status"]["state"] == "TASK_STATE_COMPLETED"
        claim = done["artifacts"][0]["parts"][0]["data"]
        assert claim["damage"] == "Crushed corner." and claim["photo"].startswith("160x120 PNG")
        assert claim["liability_limit_sdr"] == 3498.6  # 8.33 SDR x 420 kg
        video = message([{"text": "see clip", "mediaType": "video/mp4"}], extensions=[CLAIMS_EXT])
        assert "error" in send(client, video, ["text/plain"])
