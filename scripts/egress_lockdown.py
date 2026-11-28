"""Seal the sovereign-hq namespace in kind: probe, apply default-deny egress, probe again.

Usage: uv run python scripts/egress_lockdown.py          (lock down)
       uv run python scripts/egress_lockdown.py --undo   (remove the policy again)
"""

import sys
import time
from pathlib import Path

from kubernetes import client, config, utils

from sovereign_hq.core.settings import get_settings

PROBE = (
    "for url in http://shipment-tracker http://example.com; do "
    "if wget -q -T 5 -O /dev/null $url 2>/dev/null; "
    "then echo REACHED $url; else echo BLOCKED $url; fi; done"
)

settings = get_settings()
namespace = settings.kube_namespace
api = config.new_client_from_config(context=settings.kube_context)
core = client.CoreV1Api(api)


def apply(path: str) -> None:
    utils.create_from_yaml(api, path, apply=True, namespace=namespace)
    print(f"Applied {path}")


def probe(label: str) -> None:
    """Start a throwaway pod that tries the tracker inside and a website outside."""
    name = f"egress-probe-{label}"
    pod = client.V1Pod(
        metadata=client.V1ObjectMeta(name=name),
        spec=client.V1PodSpec(
            restart_policy="Never",
            containers=[
                client.V1Container(
                    name="probe", image="nginx:1.30.6-alpine", command=["sh", "-c", PROBE]
                )
            ],
        ),
    )
    core.create_namespaced_pod(namespace, pod)
    for _ in range(60):
        phase = core.read_namespaced_pod(name, namespace).status.phase
        if phase in ("Succeeded", "Failed"):
            break
        time.sleep(1)
    print(f"--- {label} ---")
    print(core.read_namespaced_pod_log(name, namespace).strip())
    core.delete_namespaced_pod(name, namespace)


if "--undo" in sys.argv:
    client.NetworkingV1Api(api).delete_namespaced_network_policy("default-deny-egress", namespace)
    print("Removed default-deny-egress: pods may reach the internet again.")
    sys.exit(0)

for manifest in ("namespace.yaml", "tracker.yaml", "sovereign/tracker-service.yaml"):
    apply(str(Path("infra/k8s") / manifest))
probe("before")
apply("infra/k8s/sovereign/egress-policy.yaml")
probe("after")
