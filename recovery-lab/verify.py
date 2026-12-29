"""End-to-end test against the running local services. Intentionally breaks demo-web."""
import json
import subprocess
import sys
from urllib.parse import quote

import lab


def read(service, path):
    return lab.kube("get", "--raw",
                    f"/api/v1/namespaces/{lab.PROFILE}/services/{service}/proxy/{path}")


def reachable():
    query = quote('up{job="demo-web"}')
    result = json.loads(read("prometheus:9090", "api/v1/query?query="+query))
    return result["data"]["result"][0]["value"][1] == "1"


def alerting():
    alerts = json.loads(read("alertmanager:9093", "api/v2/alerts"))
    return any(a["labels"]["alertname"] == "DemoWebUnavailable" for a in alerts)


def verify():
    lab.guard()
    lab.wait_for(lambda: reachable() and not alerting(), 60)
    if read("demo-web:80", "health") != "healthy":
        raise RuntimeError("Baseline failed")
    print("Verified HTTP health, Prometheus up=1 and no active incident", flush=True)
    watcher = subprocess.Popen([sys.executable, str(lab.ROOT / "lab.py"), "watch"])
    try:
        lab.inject()
        lab.wait_for(lambda: not reachable(), 40)
        lab.wait_for(alerting, 40)
        lab.record("alert_received", receiver="local")
        if watcher.wait(timeout=140) != 0:
            raise RuntimeError("Watcher failed")
        lab.wait_for(lambda: reachable() and not alerting(), 90)
        if read("demo-web:80", "health") != "healthy":
            raise RuntimeError("HTTP health did not recover")
        lab.record("alert_cleared", http_health="healthy")
    finally:
        if watcher.poll() is None:
            watcher.terminate()
            watcher.wait()
            print("Check python lab.py status. If still broken use python lab.py restore.")


if __name__ == "__main__":
    verify()
