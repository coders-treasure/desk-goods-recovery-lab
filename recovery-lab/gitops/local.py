"""Verify report sync from an isolated read-only Git service without GitHub."""
from pathlib import Path
import yaml
from bootstrap import apply, lab, NS

ROOT = Path(__file__).parent
URL = "git://desk-source.desk-argo.svc.cluster.local:9418/report.git"
LABEL = {"app": "desk-source"}


def main():
    lab.guard()
    files = {f.name: f.read_text(encoding="utf8") for f in (ROOT / "site").iterdir()
             if f.name in ("site.yaml", "index.html", "kustomization.yaml")}
    apply(dict(apiVersion="v1", kind="ConfigMap", metadata=dict(name="desk-source"), data=files))
    script = """
set -eu
mkdir -p /tmp/report.git/recovery-lab/gitops/site
cd /tmp/report.git
cp /seed/* recovery-lab/gitops/site/
git init --initial-branch=main
git add recovery-lab/gitops/site
git -c user.name=Lab -c user.email=lab@example.invalid commit -m "Local report"
exec git daemon --reuseaddr --base-path=/tmp --export-all --disable=receive-pack /tmp/report.git
"""
    container = dict(name="source", image="quay.io/argoproj/argocd:v3.6.7",
                     imagePullPolicy="IfNotPresent", command=["sh", "-c", script],
                     volumeMounts=[dict(name="seed", mountPath="/seed", readOnly=True)],
                     securityContext=dict(allowPrivilegeEscalation=False, runAsNonRoot=True,
                                          runAsUser=999, capabilities={"drop": ["ALL"]}),
                     readinessProbe=dict(tcpSocket=dict(port=9418), periodSeconds=3))
    spec = dict(automountServiceAccountToken=False, containers=[container],
                volumes=[dict(name="seed", configMap=dict(name="desk-source"))])
    apply(dict(apiVersion="apps/v1", kind="Deployment", metadata=dict(name="desk-source"),
               spec=dict(replicas=1, selector=dict(matchLabels=LABEL),
                         template=dict(metadata=dict(labels=LABEL), spec=spec))))
    apply(dict(apiVersion="v1", kind="Service", metadata=dict(name="desk-source"),
               spec=dict(selector=LABEL, ports=[dict(port=9418)])))
    lab.kube("-n", NS, "rollout", "restart", "deployment/desk-source")
    lab.wait_for(lambda: "1" == lab.kube("-n", NS, "get", "deploy/desk-source",
                                         "-o", "jsonpath={.status.readyReplicas}"), 120)
    project, app = yaml.safe_load_all((ROOT / "application.yaml").read_text())
    project["spec"]["sourceRepos"] = [URL]
    app["spec"]["source"]["repoURL"] = URL
    apply(project)
    apply(app)


if __name__ == "__main__":
    main()
