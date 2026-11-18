"""The Kubernetes server: our namespace as resources, guarded tools and an audit prompt."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from kubernetes import client, config
from kubernetes.client.rest import ApiException
from mcp import MCPError
from mcp.server import MCPServer
from mcp.server.mcpserver import (
    AcceptedElicitation,
    Elicit,
    ElicitationResult,
    Message,
    Resolve,
    UserMessage,
)
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.types import INTERNAL_ERROR, ToolAnnotations
from pydantic import BaseModel, Field

from sovereign_hq import __version__
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers import PROJECT_URL

PART_OF = "sovereign-hq"  # only deployments with this label may be managed
MAX_REPLICAS = 5
UNREACHABLE = "The cluster is not reachable. Start it with kind (Lab 30, Step 3)."


class Confirmation(BaseModel):
    """The form a person fills in before the server changes the cluster."""

    confirm: bool = Field(description="go ahead with this change?")
    reason: str = Field(description="why, for the change log")


class Cluster:
    """A small wrapper around the Kubernetes API, limited to one namespace."""

    def __init__(self, context: str, namespace: str) -> None:
        self.context = context
        self.namespace = namespace
        self._apps: client.AppsV1Api | None = None
        self._core: client.CoreV1Api | None = None

    def _apis(self) -> tuple[client.AppsV1Api, client.CoreV1Api]:
        if self._apps is None or self._core is None:
            api = config.new_client_from_config(context=self.context)
            self._apps, self._core = client.AppsV1Api(api), client.CoreV1Api(api)
        return self._apps, self._core

    def deployments(self) -> list[dict[str, Any]]:
        apps, _ = self._apis()
        selector = f"app.kubernetes.io/part-of={PART_OF}"
        found = apps.list_namespaced_deployment(self.namespace, label_selector=selector).items
        return [
            {
                "name": d.metadata.name,
                "desired": d.spec.replicas,
                "ready": d.status.ready_replicas or 0,
                "image": d.spec.template.spec.containers[0].image,
            }
            for d in found
        ]

    def pods(self) -> list[dict[str, Any]]:
        _, core = self._apis()
        return [
            {
                "name": p.metadata.name,
                "phase": p.status.phase,
                "restarts": sum(s.restart_count for s in p.status.container_statuses or []),
                "node": p.spec.node_name,
            }
            for p in core.list_namespaced_pod(self.namespace).items
        ]

    def scale(self, name: str, replicas: int) -> None:
        apps, _ = self._apis()
        body = {"spec": {"replicas": replicas}}
        apps.patch_namespaced_deployment_scale(name, self.namespace, body)

    def restart(self, name: str) -> None:
        """A rolling restart, the same way `kubectl rollout restart` does it."""
        apps, _ = self._apis()
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        annotations = {"kubectl.kubernetes.io/restartedAt": stamp}
        body = {"spec": {"template": {"metadata": {"annotations": annotations}}}}
        apps.patch_namespaced_deployment(name, self.namespace, body)


def ask_cluster(work: Callable[[], Any], error: type[Exception] = ToolError) -> Any:
    """Run one cluster call and turn any failure into a clear message for the host."""
    try:
        return work()
    except ApiException as problem:
        raise error(f"Kubernetes answered {problem.status}: {problem.reason}.") from None
    except Exception:
        raise error(UNREACHABLE) from None


def build_server(settings: Settings, cluster: Cluster | None = None) -> MCPServer:
    """An MCP server named sovereign-hq-k8s for the sovereign-hq namespace."""
    cluster = cluster or Cluster(settings.kube_context, settings.kube_namespace)
    server = MCPServer(
        "sovereign-hq-k8s",
        title="Sovereign HQ Kubernetes",
        description="Deployments and pods of the sovereign-hq namespace, with guarded changes.",
        version=__version__,
        website_url=PROJECT_URL,
        instructions="Read the cluster freely. Every change needs the person's confirmation.",
    )

    def managed(name: str) -> dict[str, Any]:
        for deployment in ask_cluster(cluster.deployments):
            if deployment["name"] == name:
                return deployment
        raise ToolError(f"{name} is not a deployment of {PART_OF} in {cluster.namespace}.")

    @server.resource("k8s://deployments", mime_type="application/json")
    def deployments() -> str:
        """The managed deployments: desired and ready replicas, and image."""
        return json.dumps(ask_cluster(cluster.deployments, ResourceError), indent=2)

    @server.resource("k8s://pods", mime_type="application/json")
    def pods() -> str:
        """The pods of the namespace: phase, restarts and node."""
        return json.dumps(ask_cluster(cluster.pods, ResourceError), indent=2)

    def confirm_scale(name: str, replicas: int) -> Elicit[Confirmation]:
        current = managed(name)["desired"]
        return Elicit(f"Scale {name} from {current} to {replicas} replicas?", Confirmation)

    def confirm_restart(name: str) -> Elicit[Confirmation]:
        managed(name)
        return Elicit(f"Restart every pod of {name}, one after another?", Confirmation)

    def refused(answer: ElicitationResult[Confirmation]) -> str | None:
        if not isinstance(answer, AcceptedElicitation):
            return f"Nothing changed: the person chose to {answer.action}."
        if not answer.data.confirm:
            return "Nothing changed: the person did not confirm."
        return None

    @server.tool(annotations=ToolAnnotations(title="Scale a deployment", idempotent_hint=True))
    def scale_deployment(
        name: str,
        replicas: Annotated[int, Field(ge=0, le=MAX_REPLICAS)],
        answer: Annotated[ElicitationResult[Confirmation], Resolve(confirm_scale)],
    ) -> str:
        """Set the number of replicas of a deployment (0 to 5), after the person confirms."""
        if (stop := refused(answer)) is not None:
            return stop
        ask_cluster(lambda: cluster.scale(name, replicas))
        return f"Scaled {name} to {replicas} replicas. Reason: {answer.data.reason}"

    @server.tool(annotations=ToolAnnotations(title="Restart a deployment"))
    def restart_deployment(
        name: str,
        answer: Annotated[ElicitationResult[Confirmation], Resolve(confirm_restart)],
    ) -> str:
        """Restart a deployment's pods one by one, after the person confirms."""
        if (stop := refused(answer)) is not None:
            return stop
        ask_cluster(lambda: cluster.restart(name))
        return f"Restarting {name}, one pod at a time. Reason: {answer.data.reason}"

    @server.prompt(title="Instant infrastructure audit")
    def cluster_audit() -> list[Message]:
        """An audit of the namespace right now: health, problems and next steps."""
        try:
            state = {"deployments": cluster.deployments(), "pods": cluster.pods()}
        except Exception:
            raise MCPError(INTERNAL_ERROR, UNREACHABLE) from None
        return [
            UserMessage(
                "You are the engineer on duty for Caravan Logistics' Kubernetes namespace "
                f"{cluster.namespace}. Using only the state below, write an audit with three "
                "parts: 1. Health (one line per deployment), 2. Problems (pods not Running, "
                "restarts, fewer ready than desired), 3. Recommended actions (at most three; "
                "mention scale_deployment or restart_deployment only if they would help).\n\n"
                f"{json.dumps(state, indent=2)}"
            )
        ]

    return server
