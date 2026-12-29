# Kubernetes recovery lab

A local Python experiment that answers one question. Can a controller recognize a specific bad release, reverse the configuration change once, and verify the new pod is ready?

The HTTP service runs in Minikube. Kubernetes restarts a crashed container, but the restarted process reads the same broken setting and exits again. The Python controller fixes that setting. The demo watcher exits after one repair. The catalog controller can keep watching.

[Offline recovery report](report.html) · [Controller](controller.py) · [Repeat test](verify_repeat.py)

## Verified results from 29 December 2026

One Python process handled two consecutive catalog crash loops in a local Minikube cluster. Each cycle deliberately set the same invalid configuration. The controller corrected it, waited for the new pod to become ready and requested the product list through the Kubernetes service proxy.

| Cycle | Injection to detection | Detection to verified response | Total |
| --- | ---: | ---: | ---: |
| 1 | 68.06 s | 17.83 s | 85.89 s |
| 2 | 58.66 s | 15.84 s | 74.50 s |

An earlier attempt restored the configuration but timed out before verification. It is excluded from the two completed cycles. The database had four orders before and after the experiment. The storefront returned all three products after recovery. These figures describe local tests of one failure type. Other crashes, data loss and production traffic are outside this experiment.

The included GitHub Actions workflow runs unit tests and builds the shop image. Both commands passed locally. The live test runs separately because it deliberately interrupts a local service.

## Continuous catalog recovery

After installing Desk Goods, run one of these commands from the lab directory.

~~~powershell
# Observe without injecting a fault. Stop with Ctrl+C.
python controller.py

# Alternatively, run two intentional catalog outages with one controller.
python verify_repeat.py
python report.py
~~~

Use one controller at a time. The verification command starts its own watcher and exits after two successful cycles. It checks that the catalog serves products before the first fault and after both repairs. It does not place orders. During either outage, the storefront may temporarily fail to load products.

The controller polls every three seconds while idle. It requires a single matching pod, the current ReplicaSet revision and owner IDs, an observed deployment generation, MODE=broken, at least two restarts, CrashLoopBackOff and exit code 42. It uses a conditional JSON patch and checks rollout readiness and a nonempty product list. Other faults are left for diagnosis. Each process permits three repairs per rolling ten minutes. Further repairs wait until a slot expires. Restarting the process resets this limit.

The controller runs on the laptop and stops on API errors, concurrent rollouts or verification timeouts. Check incidents.jsonl and run the following before retrying an interrupted test.

~~~powershell
kubectl --context recovery-lab -n recovery-lab get pods
kubectl --context recovery-lab -n recovery-lab get deployment shop-catalog -o jsonpath='{.spec.template.spec.containers[0].env[0].value}'
# Only when MODE is still broken and no watcher is running
python shop_lab.py restore
~~~

## Run on Windows

Use Python 3.10+, kubectl, Minikube and a running local Docker Linux engine. No pip packages, cloud account, hosted monitoring or paid API required. Initial downloads use internet bandwidth and images occupy local disk. Use a dedicated profile called recovery-lab.

Run these commands from the recovery-lab directory in PowerShell.

~~~powershell
python -m unittest discover -v
minikube start -p recovery-lab --driver=docker --cpus=2 --memory=2400mb --keep-context --kubernetes-version=v1.34.0 --wait-timeout=15m
python lab.py setup
python lab.py drill
Get-Content incidents.jsonl -Tail 4
Get-Content recovery.prom
python report.py
Invoke-Item ./report.html
~~~

Setup applies the sample manifest. The drill deliberately takes down only the sample single-replica app. Follow the rollout in a second terminal.

~~~powershell
kubectl --context recovery-lab -n recovery-lab get pods -w
~~~

## What to check

1. The controller verifies a loopback API server, a dedicated context, the sample deployment label, container and starting state.
2. It changes MODE from healthy to broken. The demo container exits with code 42.
3. It waits for a single non-terminating demo pod in CrashLoopBackOff after at least two restarts with the expected exit code.
4. It restores MODE once. JSON Patch tests on the deployment UID, generation and prior value prevent overwriting a newer rollout.
5. It checks that Kubernetes observed the new generation and reports a ready replica. The readiness probe calls the HTTP endpoint.

The incident log records UTC timestamps. The Prometheus text file contains the most recent successful drill's detection, recovery and total durations in seconds. Detection starts just before injecting the failure. Recovery runs from detection until readiness is observed. Polling and kubectl startup time are included. Unit tests simulate Kubernetes and do not measure real recovery. No metrics server or dashboard is required.

## Troubleshooting and stopping

If a drill stops early, inspect the deployment before attempting manual restoration. An unexpected failure does not trigger automatic retries. If MODE is still broken, use the restore command.

~~~powershell
python lab.py status
kubectl --context recovery-lab -n recovery-lab get events --sort-by=.lastTimestamp
python lab.py restore
~~~

If the cluster cannot pull BusyBox, load a local copy and repeat setup.

~~~powershell
docker pull busybox:1.37.0
minikube -p recovery-lab image load busybox:1.37.0
~~~

Stop the dedicated profile to release compute resources. This retains the local data for the next run.

~~~powershell
minikube stop -p recovery-lab
~~~

This is a controlled fault experiment. It does not diagnose arbitrary production failures. Keep the lab separate from real workloads.


## First measured result

On 26 December 2026 a local Minikube v1.34.0 drill took 27.39 seconds to detect the repeated startup failure and 5.47 seconds from detection to readiness, 32.86 seconds overall. This is a single lab observation, not an average or a production reliability guarantee.

## Monitored recovery

BusyBox serves a small page with the current pod name, a /health endpoint and a /metrics endpoint on container port 8080. The ClusterIP Service maps port 80 to it. There are two independent paths.

- Prometheus scrapes /metrics every two seconds. Six seconds of failed scrapes trigger DemoWebUnavailable. Alertmanager stores the active alert locally. No email, webhook or SMS is sent. A scrape failure can also mean a network or metrics problem.
- The Python watcher reads Kubernetes pod status. It only repairs MODE=broken when the web container repeatedly exits with code 42 in CrashLoopBackOff. It checks the deployment version before writing and exits after one recovery. An alert alone cannot trigger a repair.

Start the dedicated cluster as above. The following command runs unit tests, applies the workload and monitoring stack, starts a watcher, injects a failure, checks alert delivery and resolution, and generates report.html. It intentionally interrupts demo-web. Run only one experiment at a time.

~~~powershell
python pipeline.py
~~~

If an image pull fails inside Minikube, use Docker Desktop to cache it locally and load the image before rerunning the pipeline.

~~~powershell
foreach ($image in 'prom/prometheus:v3.5.0','prom/alertmanager:v0.28.1','grafana/grafana:12.1.1') {
    docker --context desktop-linux pull $image
    minikube -p recovery-lab image load $image
}
~~~

### Live views

Run each desired command in a separate terminal. Forwarding binds only to this computer. Press Ctrl+C to close a forward. A demo-web forward targets one pod and must be restarted after pod replacement.

| Command | View |
|---|---|
| python monitor.py grafana | http://127.0.0.1:3000/d/recovery/demo-web-recovery |
| python monitor.py demo-web | http://127.0.0.1:8080/ |
| python monitor.py prometheus | http://127.0.0.1:9090/alerts |
| python monitor.py alertmanager | http://127.0.0.1:9093/ |

Grafana grants anonymous viewer access inside this isolated lab. Keep it local. Monitoring storage is ephemeral. The five-minute percentage measures successful scrapes over available samples. The offline report retains completed experiments even after the cluster stops.

For a manual demonstration, start python lab.py watch in one terminal, then run python lab.py inject in another. The watcher returns after one repair. Running inject alone leaves the app down until watch or restore runs. Use python verify.py for an automated drill with alert checks. Stop the lab with minikube stop -p recovery-lab when finished.

## Desk Goods sample shop

Two FastAPI deployments share a PostgreSQL database. The orders service serves the UI and requests products from the catalog service. Redis caches product lists for ten seconds. Purchases use PostgreSQL stock checks and request IDs. Clicks reserve local sample stock only. No payment or personal details are collected.

With the local lab started and its namespace created, run from recovery-lab in PowerShell.

~~~powershell
docker --context desktop-linux build -t desk-shop:patched shop
minikube -p recovery-lab image load desk-shop:patched
python shop_lab.py install
python monitor.py install
python shop_lab.py open
~~~

Open http://127.0.0.1:8090/ while the forward runs. In a second terminal run python verify_shop.py to create one demo order and check cache, retries, validation and stock. Run python shop_lab.py drill to deliberately break and recover only the catalog, then python report.py to refresh the offline report. The drill exits after one repair. If interrupted, use python shop_lab.py restore when the catalog is still in broken mode.

After a monitoring rollout restart python monitor.py grafana to reconnect to the replacement pod. The two bottom panels show service availability and sample order count. The original panels track demo-web.

For offline image loading use the Docker pull and Minikube image load commands above with postgres:16-alpine and redis:7.4-alpine. Use a new IMAGE tag in shop_lab.py when rebuilding changed code. Data persists across pod replacement via the shop-data volume. Deleting the Minikube profile can remove all local orders. This isolated training app uses a shared database role and an internal Redis instance. Keep it off public networks.
