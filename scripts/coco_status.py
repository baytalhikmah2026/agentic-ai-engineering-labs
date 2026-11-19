"""Show the pricing agent's pods, the state of their attestation gate, and what the gate said."""

from kubernetes import client, config
from kubernetes.client.rest import ApiException

from sovereign_hq.core.settings import get_settings

settings = get_settings()
core = client.CoreV1Api(config.new_client_from_config(context=settings.kube_context))
pods = core.list_namespaced_pod(
    settings.kube_namespace, label_selector="app.kubernetes.io/name=pricing-agent"
).items
if not pods:
    print("No pricing-agent pods yet. Run scripts/coco_deploy.py first.")
for pod in pods:
    gate = (pod.status.init_container_statuses or [None])[0]
    if gate is None:
        state = "not started"
    elif gate.state.terminated:
        state = f"finished, exit code {gate.state.terminated.exit_code}"
    elif gate.state.waiting:
        state = f"waiting ({gate.state.waiting.reason}), restarts {gate.restart_count}"
    else:
        state = "running"
    print(f"Pod {pod.metadata.name}: {pod.status.phase}; attestation gate {state}")
    try:
        log = core.read_namespaced_pod_log(
            pod.metadata.name, settings.kube_namespace, container="attest"
        )
    except ApiException:
        log = "(no log yet)\n"
    print("  " + log.rstrip().replace("\n", "\n  "))
