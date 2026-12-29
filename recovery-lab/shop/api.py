"""Two small FastAPI services sharing a local demo database."""
import json
import os
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from uuid import UUID

import psycopg
import redis
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, PlainTextResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

ROLE = os.environ["ROLE"]
CACHE = redis.Redis(host="shop-cache", socket_connect_timeout=0.4, socket_timeout=0.4)
KEY = "shop:products:v1"


def db():
    return psycopg.connect(host="shop-db", user="shop", dbname="shop",
                           connect_timeout=3, row_factory=dict_row)


@asynccontextmanager
async def lifespan(app):
    if ROLE == "catalog":
        with db() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS products(
                id integer PRIMARY KEY, name text NOT NULL, price integer NOT NULL,
                stock integer NOT NULL CHECK(stock >= 0))""")
            conn.execute("""INSERT INTO products VALUES
                (1,'Orbit lamp',1499,30), (2,'Grid notebook',349,50), (3,'Loop mug',599,40)
                ON CONFLICT DO NOTHING""")
            conn.execute("""CREATE TABLE IF NOT EXISTS orders(
                id uuid PRIMARY KEY, product integer REFERENCES products,
                quantity integer NOT NULL, total integer NOT NULL)""")
    yield


app = FastAPI(title=f"Desk shop · {ROLE}", lifespan=lifespan)


@app.exception_handler(psycopg.Error)
def database_error(request, exc):
    return PlainTextResponse("Database unavailable", status_code=503)


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1 FROM orders LIMIT 1")
    return {"status": "healthy", "service": ROLE}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    with db() as conn:
        row = conn.execute("SELECT count(*) AS n FROM orders").fetchone()
    return f'shop_order_count{{service="{ROLE}"}} {row["n"]}\n'


class Purchase(BaseModel):
    id: UUID
    product: int = Field(strict=True, ge=1, le=3)
    quantity: int = Field(strict=True, ge=1, le=5)


if ROLE == "catalog":
    @app.get("/products")
    def catalog(response: Response):
        try:
            cached = CACHE.get(KEY)
            if cached:
                response.headers["X-Cache"] = "hit"
                return json.loads(cached)
        except (redis.RedisError, ValueError):
            pass
        with db() as conn:
            items = conn.execute("SELECT * FROM products ORDER BY id").fetchall()
        try:
            CACHE.setex(KEY, 10, json.dumps(items))
            response.headers["X-Cache"] = "miss"
        except redis.RedisError:
            response.headers["X-Cache"] = "bypass"
        return items

elif ROLE == "orders":
    @app.get("/")
    def home():
        return FileResponse("index.html")

    @app.get("/products")
    def products(response: Response):
        try:
            with urllib.request.urlopen("http://shop-catalog:8000/products", timeout=4) as result:
                response.headers["X-Cache"] = result.headers.get("X-Cache", "unknown")
                return json.load(result)
        except (OSError, ValueError) as exc:
            raise HTTPException(503, "Catalog unavailable") from exc

    @app.post("/orders")
    def buy(order: Purchase):
        with db() as conn:
            # Serialize retries of the same order, then lock only the requested stock.
            conn.execute("SELECT pg_advisory_xact_lock(%s::bigint)", (order.id.int % (2**63),))
            existing = conn.execute("SELECT * FROM orders WHERE id=%s", (order.id,)).fetchone()
            if existing:
                if (existing["product"], existing["quantity"]) != (order.product, order.quantity):
                    raise HTTPException(409, "Order ID already used for a different purchase")
                return existing
            item = conn.execute("""UPDATE products SET stock=stock-%s
                WHERE id=%s AND stock >= %s RETURNING price""",
                (order.quantity, order.product, order.quantity)).fetchone()
            if not item:
                raise HTTPException(409, "Insufficient stock")
            saved = conn.execute("INSERT INTO orders VALUES (%s,%s,%s,%s) RETURNING *",
                (order.id, order.product, order.quantity, item["price"]*order.quantity)).fetchone()
        try:
            CACHE.delete(KEY)
        except redis.RedisError:
            pass
        return saved
else:
    raise ValueError("Unknown service")


if __name__ == "__main__":
    if os.getenv("MODE") == "broken":
        raise SystemExit(42)
    uvicorn.run(app, host="0.0.0.0", port=8000)
