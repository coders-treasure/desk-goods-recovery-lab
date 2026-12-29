"""Small, read-only, loopback-only Desk Goods load test."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
import json
from math import ceil
from pathlib import Path
from time import monotonic, sleep


def read_products():
    conn = HTTPConnection("127.0.0.1", 8090, timeout=6)
    try:
        conn.request("GET", "/products")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Catalog request failed")
        products = json.loads(response.read())
        if not isinstance(products, list) or len(products) != 3:
            raise ValueError("Unexpected catalog")
        return products, response.getheader("X-Cache") == "hit"
    finally:
        conn.close()


def percentile(values, fraction):
    return round(sorted(values)[ceil(len(values) * fraction) - 1], 2) if values else None


def run():
    baseline, _ = read_products()

    def worker(_):
        samples = []
        for i in range(25):
            start = monotonic()
            try:
                products, hit = read_products()
                if products == baseline:
                    samples.append(((monotonic() - start) * 1000, hit))
            except (OSError, HTTPException, ValueError):
                pass
            if i != 24:
                sleep(max(0, 0.5 - (monotonic() - start)))
        return samples

    start = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        samples = [item for batch in pool.map(worker, range(4)) for item in batch]
    elapsed = monotonic() - start
    times = [item[0] for item in samples]
    summary = dict(workers=4, requests=100, valid=len(samples), failed=100-len(samples),
                   cache_hits=sum(hit for _, hit in samples), duration_s=round(elapsed, 2),
                   requests_per_second=round(100/elapsed, 2), p50_ms=percentile(times, .50),
                   p95_ms=percentile(times, .95), unchanged=read_products()[0] == baseline)
    output = json.dumps(summary, indent=2)
    print(output)
    Path(__file__).with_name("load-results.json").write_text(output + "\n", encoding="utf8")
    return summary["unchanged"] and not summary["failed"]


if __name__ == "__main__":
    raise SystemExit(0 if run() else 1)
