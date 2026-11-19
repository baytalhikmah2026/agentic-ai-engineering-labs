"""Deploy the attestation service and the attestation-gated pricing agent to the kind cluster.

Usage: uv run python scripts/coco_deploy.py [--stranger]
--stranger gives the node a brand-new, unknown chip, so attestation should fail.
"""

import argparse
import base64
import secrets
from pathlib import Path

from kubernetes import client, config, utils

from sovereign_hq.core.settings import get_settings

parser = argparse.ArgumentParser()
parser.add_argument("--stranger", action="store_true", help="Use an unknown chip on the node")
stranger = parser.parse_args().stranger

settings = get_settings()
ns = settings.kube_namespace
api = config.new_client_from_config(context=settings.kube_context)
trust = settings.trust_dir


def chip_file(name: str) -> str:
    """The node's simulated chip secrets: yours, or a stranger's random ones."""
    data = secrets.token_bytes(32) if stranger else (trust / name).read_bytes()
    return base64.b64encode(data).decode()


policy = {
    "apiVersion": "v1",
    "kind": "ConfigMap",
    "metadata": {"name": "trust-policy", "namespace": ns},
    "data": {"policy.yaml": (trust / "policy.yaml").read_text(encoding="utf-8")},
}
node_cpu = {
    "apiVersion": "v1",
    "kind": "Secret",
    "metadata": {"name": "node-cpu", "namespace": ns},
    "type": "Opaque",
    "data": {name: chip_file(name) for name in ("cpu_root.key", "cpu_attest.key")},
}
for body in (policy, node_cpu):
    utils.create_from_dict(api, body, namespace=ns, apply=True)
    print(f"Applied {body['kind']} {body['metadata']['name']}")
for manifest in ("trustee.yaml", "agent.yaml"):
    path = Path("infra/k8s/coco") / manifest
    utils.create_from_yaml(api, str(path), apply=True, namespace=ns)
    print(f"Applied {path}")

# New pods read the new policy and the node's chip, and attest again from the start.
core = client.CoreV1Api(api)
for name in ("attestation-service", "pricing-agent"):
    core.delete_collection_namespaced_pod(ns, label_selector=f"app.kubernetes.io/name={name}")
chip = "a STRANGER chip" if stranger else "your enrolled chip"
print(f"Restarted the pods with {chip}. Context {settings.kube_context}.")
