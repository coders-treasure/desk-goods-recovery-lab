"""Install the local report controller from pinned namespace manifests."""
import json
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab

BASE = "https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/"
NS = "desk-argo"
DEST = "desk-evidence"


def apply(resource, namespace=NS):
    subprocess.run(["kubectl", "--context", lab.PROFILE, "-n", namespace,
                    "apply", "--server-side", "-f", "-"], input=json.dumps(resource),
                   text=True, check=True, timeout=80)


def load(name, url):
    if len(sys.argv) == 2:
        return (Path(sys.argv[1]) / name).read_text(encoding="utf8")
    with urlopen(BASE + url, timeout=45) as response:
        return response.read().decode()


def main():
    lab.guard()
    for name in (NS, DEST):
        apply(dict(apiVersion="v1", kind="Namespace", metadata=dict(name=name)))
    for name in ("application", "appproject"):
        filename = "application.yaml" if name == "application" else "project.yaml"
        crd = yaml.safe_load(load(filename, f"crds/{name}-crd.yaml"))
        assert crd["metadata"]["name"] == name + "s.argoproj.io"
        apply(crd)
    base = load("namespace.yaml", "namespace-install.yaml")
    for obj in yaml.safe_load_all(base):
        if not obj:
            continue
        name = obj["metadata"]["name"]
        if any(s in name for s in ("applicationset", "notifications", "dex-server", "argocd-server")):
            continue
        if obj["kind"] not in {"Role", "RoleBinding", "ServiceAccount", "Secret", "Service",
                                "Deployment", "StatefulSet", "ConfigMap", "NetworkPolicy"}:
            raise ValueError(obj["kind"])
        if name == "argocd-cm":
            obj.setdefault("data", {})["resource.inclusions"] = (
                '- apiGroups: ["", "apps"]\n'
                '  kinds: [ConfigMap, Service, Deployment, ReplicaSet, Pod]\n'
                '  clusters: ["*"]\n')
            obj["data"]["resource.respectRBAC"] = "normal"
        if obj["kind"] in {"Deployment", "StatefulSet"}:
            spec = obj["spec"]["template"]["spec"]
            for container in spec.get("initContainers", []) + spec["containers"]:
                container["imagePullPolicy"] = "IfNotPresent"
        apply(obj)
    # Use the controller's in-cluster identity. No external credentials.
    apply(dict(apiVersion="v1", kind="Secret", metadata=dict(name="local-evidence",
               labels={"argocd.argoproj.io/secret-type": "cluster"}),
               stringData=dict(name="in-cluster", server="https://kubernetes.default.svc",
                               namespaces=DEST, config="{}")))
    for item in yaml.safe_load_all(Path(__file__).with_name("permissions.yaml").read_text()):
        apply(item, DEST)


if __name__ == "__main__":
    main()
