"""Create (or update) the sovereign-hq namespace and the shipment tracker in the kind cluster."""

from pathlib import Path

from kubernetes import config, utils

from sovereign_hq.core.settings import get_settings

settings = get_settings()
api = config.new_client_from_config(context=settings.kube_context)
for manifest in ("namespace.yaml", "tracker.yaml"):
    path = Path("infra/k8s") / manifest
    utils.create_from_yaml(api, str(path), apply=True, namespace=settings.kube_namespace)
    print(f"Applied {path}")
print(f"Done. Context {settings.kube_context}, namespace {settings.kube_namespace}.")
