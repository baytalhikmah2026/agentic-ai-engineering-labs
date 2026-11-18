"""The Kubernetes MCP server against a pretend cluster: reads, guarded changes, refusals."""

import asyncio
import json

from mcp import Client
from mcp.types import ElicitResult

from sovereign_hq.mcp_servers.k8s import build_server


class FakeCluster:
    """Behaves like our Cluster wrapper, without Kubernetes."""

    namespace = "sovereign-hq"

    def __init__(self) -> None:
        self.replicas = {"shipment-tracker": 2}
        self.restarted: list[str] = []

    def deployments(self):
        return [
            {"name": name, "desired": count, "ready": count, "image": "nginx:1.30.6-alpine"}
            for name, count in self.replicas.items()
        ]

    def pods(self):
        return [{"name": "shipment-tracker-abc12", "phase": "Running", "restarts": 0, "node": "n1"}]

    def scale(self, name, replicas):
        self.replicas[name] = replicas

    def restart(self, name):
        self.restarted.append(name)


def run(settings, cluster, answer, tool, arguments):
    async def person(context, params):
        return answer

    async def scenario():
        server = build_server(settings, cluster)
        async with Client(server, elicitation_callback=person) as client:
            listed = await client.read_resource("k8s://deployments")
            result = await client.call_tool(tool, arguments)
            return json.loads(listed.contents[0].text), result

    return asyncio.run(scenario())


def test_scaling_happens_only_after_a_confirmed_answer(settings):
    cluster = FakeCluster()
    yes = ElicitResult(action="accept", content={"confirm": True, "reason": "evening peak"})
    listed, result = run(
        settings, cluster, yes, "scale_deployment", {"name": "shipment-tracker", "replicas": 3}
    )
    assert listed[0]["desired"] == 2
    assert result.content[0].text == "Scaled shipment-tracker to 3 replicas. Reason: evening peak"
    assert cluster.replicas["shipment-tracker"] == 3


def test_guardrails_refuse_unsafe_changes(settings):
    cluster = FakeCluster()
    no = ElicitResult(action="decline")
    _, declined = run(settings, cluster, no, "restart_deployment", {"name": "shipment-tracker"})
    assert declined.content[0].text == "Nothing changed: the person chose to decline."
    _, too_many = run(
        settings, cluster, no, "scale_deployment", {"name": "shipment-tracker", "replicas": 50}
    )
    _, unknown = run(settings, cluster, no, "restart_deployment", {"name": "coredns"})
    assert too_many.is_error and unknown.is_error
    assert (cluster.replicas["shipment-tracker"], cluster.restarted) == (2, [])
