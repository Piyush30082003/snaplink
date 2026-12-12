"""SnapLink: a small URL shortener used to demonstrate a DevOps pipeline."""
import os
import secrets
import time

import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, HttpUrl

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
APP_VERSION = os.getenv("APP_VERSION", "dev")
TTL_SECONDS = int(os.getenv("LINK_TTL_SECONDS", str(60 * 60 * 24 * 30)))

app = FastAPI(title="SnapLink", version=APP_VERSION)

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Request latency", ["path"])

_client = redis.Redis.from_url(
    REDIS_URL, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
)


def get_redis() -> redis.Redis:
    return _client


class LinkIn(BaseModel):
    url: HttpUrl


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # Use the route template ("/{code}") so every short code is not a new label.
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        REQUESTS.labels(request.method, path, str(status)).inc()
        LATENCY.labels(path).observe(time.perf_counter() - start)


@app.get("/healthz")
def liveness():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/readyz")
def readiness(db: redis.Redis = Depends(get_redis)):
    try:
        db.ping()
    except redis.RedisError:
        raise HTTPException(503, "redis unavailable")
    return {"status": "ready"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/links", status_code=201)
def create_link(body: LinkIn, db: redis.Redis = Depends(get_redis)):
    for _ in range(5):
        code = secrets.token_urlsafe(5)
        # nx=True means "only set if the key does not exist", so no overwrites.
        if db.set(f"link:{code}", str(body.url), nx=True, ex=TTL_SECONDS):
            return {"code": code, "path": f"/{code}"}
    raise HTTPException(503, "could not allocate a code")


@app.get("/{code}")
def follow(code: str, db: redis.Redis = Depends(get_redis)):
    target = db.get(f"link:{code}")
    if target is None:
        raise HTTPException(404, "not found")
    return RedirectResponse(target, status_code=307)
