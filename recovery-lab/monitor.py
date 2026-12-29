"""Provision the lab's local monitoring stack using kubectl and Python stdlib."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from lab import PROFILE, guard, kube

PROM = """global:
  scrape_interval: 2s
  scrape_timeout: 1s
  evaluation_interval: 2s
rule_files: [/etc/lab/rules.yml]
alerting:
  alertmanagers:
  - static_configs:
    - targets: ['alertmanager:9093']
scrape_configs:
- job_name: demo-web
  fallback_scrape_protocol: PrometheusText0.0.4
  static_configs:
  - targets: ['demo-web:80']
"""
RULES = """groups:
- name: availability
  rules:
  - alert: DemoWebUnavailable
    expr: up{job="demo-web"} == 0
    for: 6s
    labels:
      severity: warning
    annotations:
      summary: Demo web metrics have been unreachable for six seconds.
"""
ALERTS = """route:
  receiver: local
  group_wait: 1s
  group_interval: 3s
  repeat_interval: 1h
receivers:
- name: local
"""
SOURCE = """apiVersion: 1
datasources:
- name: Prometheus
  type: prometheus
  uid: localprom
  access: proxy
  url: http://prometheus:9090
  isDefault: true
  jsonData:
    timeInterval: 2s
"""
PROVIDER = """apiVersion: 1
providers:
- name: Lab
  type: file
  options:
    path: /etc/lab/dashboards
"""


SHOP_PROM = """- job_name: shop
  static_configs:
  - targets: ['shop-catalog:8000', 'shop-orders:8000']
"""
SHOP_RULES = """  - alert: ShopServiceUnavailable
    expr: up{job="shop"} == 0
    for: 6s
    labels:
      severity: warning
    annotations:
      summary: A shop service is unreachable.
"""


def dashboard(shop=False):
    panels = []
    for i, (title, expr, unit) in enumerate([
        ("Service reachable", 'up{job="demo-web"}', "short"),
        ("Successful scrapes · 5 min", '100 * avg_over_time(up{job="demo-web"}[5m])', "percent"),
        ("Firing alerts", 'sum(ALERTS{alertname="DemoWebUnavailable",alertstate="firing"}) or vector(0)', "short"),
        ("Availability over time · 1 = reachable", 'up{job="demo-web"}', "short"),
        ("Scrape duration", 'scrape_duration_seconds{job="demo-web"}', "s"),
    ]):
        stat = i < 3
        threshold = [1, 99, 1, 1, 1][i]
        colors = ["red", "green"] if i != 2 else ["green", "red"]
        panels.append(dict(id=i+1, title=title, type="stat" if stat else "timeseries",
            gridPos=dict(x=i*8 if stat else (i-3)*12, y=0 if stat else 5,
                         w=8 if stat else 12, h=5 if stat else 10),
            datasource=dict(type="prometheus", uid="localprom"),
            targets=[dict(refId="A", expr=expr, instant=stat, range=not stat, legendFormat="demo-web")],
            fieldConfig=dict(defaults=dict(unit=unit, thresholds=dict(mode="absolute",
                steps=[dict(color=colors[0], value=None), dict(color=colors[1], value=threshold)])),
                overrides=[])))
    if shop:
        for i, (title, expr) in enumerate([
            ("Shop service availability", 'up{job="shop"}'),
            ("Saved sample orders", 'shop_order_count{service="orders"}'),
        ]):
            panels.append(dict(id=6+i, title=title, type="timeseries",
                gridPos=dict(x=12*i, y=15, w=12, h=9),
                datasource=dict(type="prometheus", uid="localprom"),
                targets=[dict(refId="A", expr=expr, legendFormat="{{instance}}")]))
    return dict(uid="recovery", title="Demo web recovery", schemaVersion=39, refresh="5s",
                time={"from":"now-15m", "to":"now"}, panels=panels)


def resources(shop=False):
    apps = [
        ("alertmanager", 9093, "prom/alertmanager:v0.28.1",
         {"alerts.yml": ALERTS}, ["--config.file=/etc/lab/alerts.yml", "--cluster.listen-address="]),
        ("prometheus", 9090, "prom/prometheus:v3.5.0",
         {"prom.yml": PROM + (SHOP_PROM if shop else ""),
          "rules.yml": RULES + (SHOP_RULES if shop else "")},
         ["--config.file=/etc/lab/prom.yml", "--storage.tsdb.path=/prometheus",
          "--storage.tsdb.retention.time=6h", "--storage.tsdb.retention.size=128MB"]),
        ("grafana", 3000, "grafana/grafana:12.1.1",
         {"source.yml": SOURCE, "provider.yml": PROVIDER, "lab.json": json.dumps(dashboard(shop))}, []),
    ]
    for name, port, image, files, args in apps:
        meta = dict(name=name, namespace=PROFILE)
        labels = dict(app=name)
        yield dict(apiVersion="v1", kind="ConfigMap", metadata=meta, data=files)
        container = dict(name=name, image=image, imagePullPolicy="IfNotPresent",
            ports=[dict(containerPort=port)], args=args,
            resources=dict(requests=dict(cpu="20m", memory="32Mi"),
                           limits=dict(cpu="500m", memory="320Mi")),
            securityContext=dict(allowPrivilegeEscalation=False, capabilities=dict(drop=["ALL"])),
            readinessProbe=dict(httpGet=dict(path="/api/health" if name=="grafana" else "/-/ready",
                                              port=port), periodSeconds=3, timeoutSeconds=2))
        mounts = {"source.yml":"/etc/grafana/provisioning/datasources/local.yml",
                  "provider.yml":"/etc/grafana/provisioning/dashboards/local.yml",
                  "lab.json":"/etc/lab/dashboards/lab.json"}
        container["volumeMounts"] = [dict(name="config", subPath=f, readOnly=True,
            mountPath=mounts.get(f, "/etc/lab/"+f)) for f in files]
        if name == "grafana":
            container["env"] = [dict(name="GF_"+key, value=value) for key,value in {
                "AUTH_ANONYMOUS_ENABLED":"true", "AUTH_ANONYMOUS_ORG_ROLE":"Viewer",
                "AUTH_DISABLE_LOGIN_FORM":"true", "AUTH_BASIC_ENABLED":"false",
                "SECURITY_DISABLE_INITIAL_ADMIN_CREATION":"true",
                "ANALYTICS_REPORTING_ENABLED":"false", "ANALYTICS_CHECK_FOR_UPDATES":"false",
                "ANALYTICS_CHECK_FOR_PLUGIN_UPDATES":"false", "PLUGINS_PREINSTALL_DISABLED":"true"
            }.items()]
        checksum = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
        pod = dict(metadata=dict(labels=labels, annotations={"lab-config":checksum}),
            spec=dict(automountServiceAccountToken=False, containers=[container],
                      volumes=[dict(name="config", configMap=dict(name=name))]))
        yield dict(apiVersion="apps/v1", kind="Deployment", metadata=meta,
                   spec=dict(replicas=1, selector=dict(matchLabels=labels), template=pod))
        yield dict(apiVersion="v1", kind="Service", metadata=meta,
                   spec=dict(selector=labels, ports=[dict(port=port, targetPort=port)]))


def install():
    shop = bool(kube("get", "deployment/shop-catalog", "--ignore-not-found", "-o", "name"))
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "monitoring.json"
        path.write_text(json.dumps(dict(apiVersion="v1", kind="List", items=list(resources(shop)))),
                        encoding="utf8")
        print(kube("apply", "-f", str(path)))


PORTS = {"grafana":"3000:3000", "prometheus":"9090:9090",
         "alertmanager":"9093:9093", "demo-web":"8080:80"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", *PORTS])
    action = parser.parse_args().action
    guard()
    if action == "install":
        install()
    else:
        subprocess.run(["kubectl","--context",PROFILE,"-n",PROFILE,"port-forward",
                        "--address=127.0.0.1","svc/"+action, PORTS[action]], check=True)
