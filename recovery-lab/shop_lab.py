"""Install the local demo store. No external ports, payments or cloud resources."""
import argparse
import json
import secrets
import subprocess

import lab

IMAGE = "desk-shop:patched"


def apply(resource):
    # Server-side apply keeps the generated credential out of annotations and arguments.
    subprocess.run(["kubectl", "--context", lab.PROFILE, "-n", lab.PROFILE,
                    "apply", "--server-side", "-f", "-"], text=True,
                   input=json.dumps(resource), check=True, timeout=35)


def resources():
    yield dict(apiVersion="v1", kind="PersistentVolumeClaim", metadata=dict(name="shop-data"),
               spec=dict(accessModes=["ReadWriteOnce"], storageClassName="standard",
                         resources=dict(requests=dict(storage="256Mi"))))
    for name, image, port, memory in [
        ("shop-db", "postgres:16-alpine", 5432, 180),
        ("shop-cache", "redis:7.4-alpine", 6379, 48),
        ("shop-catalog", IMAGE, 8000, 112),
        ("shop-orders", IMAGE, 8000, 112),
    ]:
        api = image == IMAGE
        labels = {"app": name, "lab": lab.PROFILE}
        meta = dict(name=name, labels=labels)
        yield dict(apiVersion="v1", kind="Service", metadata=meta,
                   spec=dict(selector=labels, ports=[dict(port=port, targetPort=port)]))
        probe = dict(httpGet=dict(path="/health", port=port)) if api else dict(tcpSocket=dict(port=port))
        container = dict(name="web" if api else name, image=image, imagePullPolicy="IfNotPresent",
            ports=[dict(containerPort=port)], env=[],
            readinessProbe=dict(**probe, periodSeconds=4, timeoutSeconds=3),
            resources=dict(requests=dict(memory="32Mi", cpu="10m"),
                           limits=dict(memory=f"{memory}Mi", cpu="300m")),
            securityContext=dict(allowPrivilegeEscalation=False))
        pod = dict(automountServiceAccountToken=False, containers=[container])
        if api:
            container["env"] = [dict(name="MODE", value="healthy"),
                                dict(name="ROLE", value=name.split("-")[1])]
            container["securityContext"].update(runAsNonRoot=True, capabilities={"drop":["ALL"]})
        if name != "shop-cache":
            container["env"].append(dict(name="PGPASSWORD" if api else "POSTGRES_PASSWORD",
                valueFrom=dict(secretKeyRef=dict(name="shop-login", key="password"))))
        if name == "shop-db":
            container["env"].extend([dict(name="POSTGRES_USER", value="shop"),
                                     dict(name="PGDATA", value="/var/lib/postgresql/data/shop")])
            container["args"] = ["-c","shared_buffers=16MB","-c","max_connections=20"]
            container["volumeMounts"] = [dict(name="data", mountPath="/var/lib/postgresql/data")]
            pod["volumes"] = [dict(name="data", persistentVolumeClaim=dict(claimName="shop-data"))]
        if name == "shop-cache":
            container["args"] = ["redis-server", "--maxmemory", "12mb", "--maxmemory-policy",
                                 "allkeys-lru", "--save", "", "--appendonly", "no"]
        yield dict(apiVersion="apps/v1", kind="Deployment", metadata=meta,
                   spec=dict(replicas=1, strategy=dict(type="Recreate"), selector=dict(matchLabels=labels),
                             template=dict(metadata=dict(labels=labels), spec=pod)))


def install(data_only=False):
    if not lab.kube("get", "secret/shop-login", "--ignore-not-found", "-o", "name"):
        apply(dict(apiVersion="v1", kind="Secret", metadata=dict(name="shop-login"),
                   stringData=dict(password=secrets.token_urlsafe(32))))
    for resource in resources():
        if data_only and resource["metadata"]["name"] == "shop-catalog":
            return
        apply(resource)
        if resource["kind"] == "Deployment":
            name = resource["metadata"]["name"]
            lab.wait_for(lambda: lab.ready(json.loads(lab.kube("get", "deployment/"+name, "-o", "json"))), 150)
            print(name, "ready", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["install", "data", "open", "drill", "restore"])
    action = cli.parse_args().action
    lab.guard()
    if action in ("install", "data"):
        install(data_only=action == "data")
    elif action == "open":
        subprocess.run(["kubectl", "--context", lab.PROFILE, "-n", lab.PROFILE, "port-forward",
                        "--address=127.0.0.1", "svc/shop-orders", "8090:8000"], check=True)
    else:
        lab.DEPLOY = "deployment/shop-catalog"
        if action == "drill":
            lab.drill()
        else:
            lab.patch(lab.get_deploy(), "broken", "healthy")
            lab.wait_for(lambda: lab.ready(lab.get_deploy()))
