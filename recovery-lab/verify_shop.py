"""Run with the shop open. Creates one sample order per run."""
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4

BASE = "http://127.0.0.1:8090"


def request(path, data=None):
    req = Request(BASE + path, data=json.dumps(data).encode() if data else None,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        return json.load(response), response.headers.get("X-Cache")


def verify():
    before, _ = request("/products")
    items, cache = request("/products")
    assert before == items and cache == "hit"
    item = next(p for p in items if p["stock"])
    purchase = dict(id=str(uuid4()), product=item["id"], quantity=1)
    saved, _ = request("/orders", purchase)
    assert saved["total"] == item["price"]
    assert request("/orders", purchase)[0] == saved
    for qty, status in [(2, 409), (0, 422)]:
        try:
            request("/orders", dict(purchase, quantity=qty))
        except HTTPError as exc:
            assert exc.code == status
        else:
            raise AssertionError("Bad order accepted")
    after, _ = request("/products")
    assert next(p for p in after if p["id"] == item["id"])["stock"] == item["stock"]-1
    print("PASS: cache hit, order, retry, conflict, validation and single stock decrement")


if __name__ == "__main__":
    verify()
