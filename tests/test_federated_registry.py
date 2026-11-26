"""Federated registries: only signed cards get listed, and a search reaches the peer registry."""

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from sovereign_hq.federation.card import sign_card
from sovereign_hq.federation.carrier import CarrierDesk, partner_card
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import load_partner
from sovereign_hq.federation.registry import RegistryStore, registry_app
from sovereign_hq.federation.server import build_app

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"
LANE = "Antwerp BE->Riyadh SA"


def gulf_app(tmp_path, card_key: str, published_key: str):
    gulf = load_partner(PARTNERS, "gulf-reefer")
    gulf = gulf.model_copy(update={"public_url": "http://gulf.test"})
    signer, published = agent_key(tmp_path, card_key), agent_key(tmp_path, published_key)
    card = sign_card(partner_card(gulf), signer, gulf.public_url)
    return build_app(card, CarrierDesk(gulf, signer), published.public_key())


def two_registries(tmp_path, gulf):
    """eu and gcc know each other; every call between them stays inside this test."""
    apps = {}

    def new_client() -> httpx.AsyncClient:
        mounts = {f"http://{host}": httpx.ASGITransport(app=app) for host, app in apps.items()}
        return httpx.AsyncClient(mounts=mounts)

    for name, peer in (("eu", "gcc"), ("gcc", "eu")):
        store = RegistryStore(tmp_path / f"registry-{name}.json")
        url, peer_url = f"http://{name}.test", f"http://{peer}.test"
        apps[f"{name}.test"] = registry_app(name, url, store, [peer_url], new_client)
    apps["gulf.test"] = gulf
    return TestClient(apps["eu.test"]), TestClient(apps["gcc.test"])


def test_an_agent_listed_in_gcc_is_found_by_asking_eu(tmp_path):
    eu, gcc = two_registries(tmp_path, gulf_app(tmp_path, "gulf-reefer", "gulf-reefer"))
    listed = gcc.post("/listings", json={"url": "http://gulf.test"})
    assert listed.status_code == 200 and f"lane:{LANE}" in listed.json()["tags"]
    found = eu.get("/listings", params={"skill": "freight-quote", "lane": LANE}).json()
    assert [(item["name"], item["registry"]) for item in found] == [
        ("Gulf Reefer Lines Freight Desk", "gcc")
    ]
    assert eu.get("/listings", params={"lane": LANE, "hops": 0}).json() == []
    assert eu.get("/listings", params={"lane": "Oslo NO->Bergen NO", "hops": 3}).json() == []


def test_a_card_signed_with_an_unpublished_key_is_not_listed(tmp_path):
    eu, gcc = two_registries(tmp_path, gulf_app(tmp_path, "impostor", "gulf-reefer"))
    refused = gcc.post("/listings", json={"url": "http://gulf.test"})
    assert refused.status_code == 422 and "signature check failed" in refused.json()["detail"]
    assert gcc.get("/registry").json()["listings"] == 0
