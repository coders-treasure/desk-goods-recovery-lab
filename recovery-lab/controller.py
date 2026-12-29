"""Local Desk Goods catalog controller. Run a single instance per lab."""
import argparse
import json
import subprocess
import time
from collections import deque

import lab

TARGET = "shop-catalog"
WINDOW = 600
LIMIT = 3


def owner(resource, kind):
    for ref in resource["metadata"].get("ownerReferences", []):
        if ref.get("controller") and ref["kind"] == kind:
            return ref


def broken_mode(spec):
    web = spec["containers"][0]
    return (web["name"] == "web" and web.get("env", [])[:1] ==
            [{"name": "MODE", "value": "broken"}])


def candidate(deploy):
    meta = deploy["metadata"]
    if (meta["name"] != TARGET or deploy["spec"].get("paused")
            or meta.get("deletionTimestamp")
            or deploy.get("status", {}).get("observedGeneration") != meta["generation"]
            or not broken_mode(deploy["spec"]["template"]["spec"])):
        return
    pods = json.loads(lab.kube("get", "pods", "-l",
                      "app=shop-catalog,lab=recovery-lab", "-o", "json"))["items"]
    if len(pods) != 1 or not lab.failure(pods[0]) or not broken_mode(pods[0]["spec"]):
        return
    parent = owner(pods[0], "ReplicaSet")
    if not parent:
        return
    rs = json.loads(lab.kube("get", "replicaset/" + parent["name"], "-o", "json"))
    root = owner(rs, "Deployment")
    revision = "deployment.kubernetes.io/revision"
    rev = meta.get("annotations", {}).get(revision)
    if (root and root["uid"] == meta["uid"] and parent["uid"] == rs["metadata"]["uid"]
            and rev and rev == rs["metadata"].get("annotations", {}).get(revision)):
        return pods[0]["metadata"]["name"]


def products_available():
    path = "/api/v1/namespaces/recovery-lab/services/shop-catalog:8000/proxy/products"
    try:
        products = json.loads(lab.kube("get", "--raw", path))
        return isinstance(products, list) and len(products) > 0
    except (subprocess.SubprocessError, ValueError):
        return False


def watch(stop_after=None):
    lab.guard()
    lab.DEPLOY = "deployment/" + TARGET
    attempts = deque()
    count = 0
    blocked = False
    lab.record("controller_started", limit=LIMIT, window_seconds=WINDOW)
    while True:
        deploy = lab.get_deploy()
        pod = candidate(deploy)
        now = time.monotonic()
        while attempts and now - attempts[0] >= WINDOW:
            attempts.popleft()
        if pod and len(attempts) >= LIMIT:
            if not blocked:
                lab.record("repair_deferred", pod=pod, reason="rate_limit")
                blocked = True
        elif pod:
            blocked = False
            attempts.append(now)
            lab.heal(deploy, pod)
            lab.wait_for(products_available, timeout=45)
            count += 1
            lab.record("catalog_verified", pod=pod, repair=count, detected_clock=now,
                       recovery_seconds=round(time.monotonic() - now, 2))
            if stop_after and count >= stop_after:
                return
        time.sleep(3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop-after", type=int, help="exit after N verified recoveries")
    args = parser.parse_args()
    if args.stop_after is not None and args.stop_after < 1:
        parser.error("N must be positive")
    try:
        watch(args.stop_after)
    except KeyboardInterrupt:
        print("Controller stopped.")
    except (RuntimeError, TimeoutError, subprocess.SubprocessError, OSError, ValueError) as exc:
        lab.record("stopped", reason=str(exc))
        raise SystemExit(1) from exc
