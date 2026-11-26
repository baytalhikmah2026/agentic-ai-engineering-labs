"""Federated registries: regional agent directories that check cards and ask each other.

No single company owns the directory. Each region runs its own registry; an agent lists itself in
one of them, and the registry only accepts it after checking the agent's signed card. A search
looks locally first, then asks peer registries, which ask theirs, up to a hop limit. Registries
pass along the addresses they have already visited, so a question never runs in circles.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from sovereign_hq.federation.discovery import discover


class Listing(BaseModel):
    url: str
    name: str
    organization: str
    country: str
    skills: list[str]
    tags: list[str]
    listed_at: datetime
    registry: str


class AddRequest(BaseModel):
    url: str


class RegistryError(RuntimeError):
    """The registry refused a request."""


def matches(listing: Listing, skill: str, lane: str, country: str) -> bool:
    """Empty filters match everything; a lane looks like 'Antwerp BE->Riyadh SA'."""
    if skill and skill not in listing.skills:
        return False
    if lane and f"lane:{lane}" not in listing.tags:
        return False
    return not country or listing.country == country.upper()


class RegistryStore:
    """One registry's listings, saved in a JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.listings = {url: Listing.model_validate(item) for url, item in raw.items()}

    def add(self, listing: Listing) -> None:
        self.listings[listing.url] = listing
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {url: item.model_dump(mode="json") for url, item in self.listings.items()}
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def search(self, skill: str, lane: str, country: str) -> list[Listing]:
        return [item for item in self.listings.values() if matches(item, skill, lane, country)]


def registry_app(
    name: str,
    public_url: str,
    store: RegistryStore,
    peers: list[str],
    new_client: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(timeout=10),
) -> FastAPI:
    """One regional registry: list verified agents, search here and at the peers."""
    app = FastAPI(title=f"Agent registry {name}")
    me = public_url.rstrip("/")

    @app.get("/registry")
    def about() -> dict:
        return {"name": name, "url": me, "peers": peers, "listings": len(store.listings)}

    @app.post("/listings")
    async def add(request: AddRequest) -> Listing:
        async with new_client() as http:
            found = await discover(request.url.rstrip("/"), http)
        if not found.verified:
            raise HTTPException(status_code=422, detail=f"not listed: {found.problem}")
        listing = Listing(
            url=found.url,
            name=found.name,
            organization=found.organization,
            country=found.country,
            skills=found.skills,
            tags=found.tags,
            listed_at=datetime.now(UTC),
            registry=name,
        )
        store.add(listing)
        return listing

    @app.get("/listings")
    async def search(
        skill: str = "",
        lane: str = "",
        country: str = "",
        hops: Annotated[int, Query(ge=0, le=3)] = 1,
        seen: str = "",
    ) -> list[Listing]:
        found = {item.url: item for item in store.search(skill, lane, country)}
        visited = {url for url in seen.split(",") if url} | {me}
        ask = [peer.rstrip("/") for peer in peers if peer.rstrip("/") not in visited]
        if hops > 0 and ask:
            params = {
                "skill": skill,
                "lane": lane,
                "country": country,
                "hops": hops - 1,
                "seen": ",".join(sorted(visited | set(ask))),
            }
            async with new_client() as http:
                for peer in ask:
                    try:
                        response = await http.get(f"{peer}/listings", params=params)
                        response.raise_for_status()
                    except httpx.HTTPError:
                        continue  # a peer that is down doesn't stop the search
                    for item in response.json():
                        found.setdefault(item["url"], Listing.model_validate(item))
        return list(found.values())

    return app


def register_agent(registry_url: str, agent_url: str) -> Listing:
    response = httpx.post(f"{registry_url.rstrip('/')}/listings", json={"url": agent_url})
    if response.status_code == 422:
        raise RegistryError(response.json()["detail"])
    response.raise_for_status()
    return Listing.model_validate(response.json())


def find_agents(
    registry_url: str, skill: str = "", lane: str = "", country: str = "", hops: int = 1
) -> list[Listing]:
    params = {"skill": skill, "lane": lane, "country": country, "hops": hops}
    response = httpx.get(f"{registry_url.rstrip('/')}/listings", params=params, timeout=30)
    response.raise_for_status()
    return [Listing.model_validate(item) for item in response.json()]
