"""Local-only Kubernetes failure drill. No external Python dependencies."""
import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
PROFILE = "recovery-lab"
DEPLOY = "deployment/demo-web"
MODE = "/spec/template/spec/containers/0/env/0/value"


def kube(*args):
    command = ["kubectl", "--context", PROFILE, "-n", PROFILE,
               "--request-timeout=10s", *args]
    return subprocess.check_output(command, text=True, timeout=25).strip()


def guard():
    server = kube("config", "view", "--minify", "-o",
                  "jsonpath={.clusters[0].cluster.server}")
    if urlparse(server).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("Expected a loopback Minikube API endpoint")


def record(event, **details):
    line = json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), workload=DEPLOY.split("/")[-1],
                           event=event, **details))
    print(line, flush=True)
    with (ROOT / "incidents.jsonl").open("a", encoding="utf8") as log:
        print(line, file=log)


def ready(deploy):
    status = deploy.get("status", {})
    return (status.get("observedGeneration") == deploy["metadata"]["generation"]
            and status.get("updatedReplicas") == 1
            and status.get("readyReplicas") == 1
            and status.get("unavailableReplicas", 0) == 0)


def failure(pod):
    if pod["metadata"].get("deletionTimestamp"):
        return False
    for c in pod.get("status", {}).get("containerStatuses", []):
        if (c["name"] == "web" and c.get("restartCount", 0) >= 2
                and c.get("state", {}).get("waiting", {}).get("reason") == "CrashLoopBackOff"
                and c.get("lastState", {}).get("terminated", {}).get("exitCode") == 42):
            return True
    return False


def get_deploy():
    d = json.loads(kube("get", DEPLOY, "-o", "json"))
    container = d["spec"]["template"]["spec"]["containers"][0]
    if (d["metadata"].get("labels", {}).get("lab") != PROFILE
            or container["name"] != "web" or container["env"][0]["name"] != "MODE"
            or d["spec"]["replicas"] != 1):
        raise RuntimeError("Unexpected workload, refusing to modify it")
    return d


def patch(deploy, old, new):
    ops = [{"op": "test", "path": "/metadata/uid", "value": deploy["metadata"]["uid"]},
           {"op": "test", "path": "/metadata/generation", "value": deploy["metadata"]["generation"]},
           {"op": "test", "path": MODE, "value": old},
           {"op": "replace", "path": MODE, "value": new}]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "change.json"
        path.write_text(json.dumps(ops), encoding="utf8")
        kube("patch", DEPLOY, "--type=json", "--patch-file", str(path))


def wait_for(check, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(2)
    raise TimeoutError("Condition not met. Inspect pods and events before retrying.")


def crash():
    target = DEPLOY.split("/")[-1]
    pods = json.loads(kube("get", "pods", "-l", "app="+target, "-o", "json"))["items"]
    if len(pods) == 1 and failure(pods[0]):
        return pods[0]["metadata"]["name"]


def heal(broken, pod):
    record("crash_detected", pod=pod, exit_code=42)
    patch(broken, "broken", "healthy")
    record("configuration_restored")

    def recovered():
        current = get_deploy()
        if (current["metadata"]["uid"] != broken["metadata"]["uid"]
                or current["metadata"]["generation"] != broken["metadata"]["generation"] + 1):
            raise RuntimeError("Rollout changed during recovery")
        return ready(current)

    wait_for(recovered)


def watch():
    """Observe externally injected failures. One repair per process at most."""
    print("Watching demo-web for one known failure. Ctrl+C stops observation.", flush=True)
    while True:
        deployment = get_deploy()
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        if container["env"][0]["value"] == "broken":
            pod = crash()
            if pod:
                start = time.monotonic()
                heal(deployment, pod)
                record("watch_recovered", recovery_seconds=round(time.monotonic()-start, 2))
                return
        time.sleep(3)


def inject():
    before = get_deploy()
    if not ready(before):
        raise RuntimeError("Start with a ready deployment")
    start = time.monotonic()
    patch(before, "healthy", "broken")
    record("failure_injected")
    broken = get_deploy()
    if (broken["metadata"]["generation"] != before["metadata"]["generation"] + 1
            or broken["metadata"]["uid"] != before["metadata"]["uid"]):
        raise RuntimeError("Concurrent rollout detected")
    return start, broken


def drill():
    start, broken = inject()
    pod = wait_for(crash)
    detected = time.monotonic()
    heal(broken, pod)
    end = time.monotonic()
    metrics = dict(detection_seconds=round(detected-start, 2),
                   recovery_seconds=round(end-detected, 2),
                   total_seconds=round(end-start, 2))
    record("ready", **metrics)
    (ROOT / "recovery.prom").write_text(
        "".join(f"lab_{key} {value}\n" for key, value in metrics.items()), encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["setup", "status", "drill", "restore", "watch", "inject"])
    action = parser.parse_args().action
    guard()
    if action == "setup":
        print(kube("apply", "-f", str(ROOT / "workload.yaml")))
        wait_for(lambda: ready(get_deploy()), 180)
    elif action == "drill":
        drill()
    elif action == "watch":
        watch()
    elif action == "inject":
        inject()
    elif action == "restore":
        patch(get_deploy(), "broken", "healthy")
        wait_for(lambda: ready(get_deploy()))
        record("manual_restore")
    print(kube("get", "deploy,pods,svc"))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, TimeoutError, subprocess.SubprocessError, OSError) as exc:
        record("stopped", reason=str(exc))
        raise SystemExit(1) from exc
