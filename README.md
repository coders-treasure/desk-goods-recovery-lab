# Desk Goods · Kubernetes recovery lab

This project tests two useful properties of a small online shop. Can a controller restore a catalog when Kubernetes keeps restarting it with the same faulty setting? Can a customer retry an order without decrementing stock twice?

The shop uses FastAPI, PostgreSQL and Redis. A Python process watches the catalog in Minikube. Prometheus, Alertmanager and Grafana track availability. Argo CD manages a separate report site so it does not race the recovery controller.

## Local results

| Experiment | Result |
| --- | --- |
| Repeated failure | One controller handled two consecutive catalog failures. After detection the API served products in 17.83 s and 15.84 s. Total elapsed times were 85.89 s and 74.50 s. |
| Retry safety | Reusing the same purchase ID reduced inventory once. |
| GitOps | Argo CD synced the report from an internal read-only Git service. Scaling the report from one replica to two triggered drift. After reconciliation the count was one and the report returned HTTP content. |
| Image scan | Trivy 0.77.0 found 56 high and zero critical package findings. Updating FastAPI and Starlette cleared three high findings. The second scan using the same database reported 53 high OS findings with no fix listed and zero critical findings. |
| Catalog read test | Four workers made 100 local GET requests per run. All responses matched the original product list in both runs. Four existing orders remained in the database. |

The first load test recorded 96 cache hits, 8.28 requests/s and 250 ms p95. The patched run recorded 97 hits, 6.67 requests/s and 1,094 ms p95 during GitOps startup. The runs had different background loads and cannot isolate the effect of the dependency update. These are small local experiments, not production capacity estimates. One earlier recovery attempt timed out before verification.

## Try it

Run these commands from the repository root with Python 3.11 and Docker.

~~~sh
python -m unittest discover -s recovery-lab -v
docker build -t desk-shop:patched recovery-lab/shop
~~~

Follow the [Minikube setup](recovery-lab/README.md) to deploy the shop. For a read-only benchmark run the port forward and test in separate terminals.

~~~sh
python recovery-lab/shop_lab.py open
python recovery-lab/load_test.py
~~~

The [workflow](.github/workflows/recovery-lab.yml) tests and builds the app and fails on high or critical findings with published fixes. To include unfixed findings locally, run the following with Trivy installed.

~~~sh
trivy image --scanners vuln --severity HIGH,CRITICAL --format json --output findings.json desk-shop:patched
python recovery-lab/scan_summary.py findings.json
~~~

## GitOps demo

Use only a dedicated local Minikube profile named recovery-lab. The optional bootstrap requires PyYAML. It installs the Application and AppProject CRDs, a namespace-scoped subset of Argo CD v3.6.7 and a role for the report namespace. There is no external dashboard or public service. Allow time for initial image pulls.

~~~sh
python -m pip install PyYAML
python recovery-lab/gitops/bootstrap.py
python recovery-lab/gitops/local.py
kubectl --context recovery-lab -n desk-argo get application lab-report
kubectl --context recovery-lab -n desk-evidence get deploy lab-report
~~~

Wait for Synced and Healthy before testing drift. Scale the report to two replicas and watch it return to one.

~~~sh
kubectl --context recovery-lab -n desk-evidence scale deploy/lab-report --replicas=2
kubectl --context recovery-lab -n desk-evidence wait --for=jsonpath='{.spec.replicas}'=1 deployment/lab-report --timeout=120s
kubectl --context recovery-lab -n desk-evidence port-forward --address=127.0.0.1 svc/lab-report 8091:8080
~~~

Open http://127.0.0.1:8091/ for the report. The site uses a committed HTML snapshot. To switch from the local Git service to the public repository, verify the owner and branch in [application.yaml](recovery-lab/gitops/application.yaml), then run the following only after the repository is available.

~~~sh
kubectl --context recovery-lab -n desk-argo apply --server-side -f recovery-lab/gitops/application.yaml
~~~

Stop the lab with `minikube stop -p recovery-lab`. This retains the local volume. Do not expose this training app to the public internet.
