import json
import logging
import time
import uuid
from collections import Counter

from fastapi import Request
from sqlalchemy import text

from .config import get_settings
from .database import SessionLocal
from .storage import get_storage

REQUESTS = Counter()


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }, ensure_ascii=False)


async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    route = request.scope.get("route")
    path_label = getattr(route, "path", None) or "unmatched"
    REQUESTS[(request.method, path_label, response.status_code)] += 1
    response.headers["Server-Timing"] = "app;dur={:.1f}".format((time.monotonic() - started) * 1000)
    return response


def dependency_status():
    result = {}
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        result["database"] = "ok"
    except Exception:
        result["database"] = "unavailable"
    settings = get_settings()
    if settings.rate_limit_backend == "memory":
        result["redis"] = "development-memory"
    else:
        try:
            import redis
            redis.Redis.from_url(settings.redis_url).ping()
            result["redis"] = "ok"
        except Exception:
            result["redis"] = "unavailable"
    try:
        result["storage"] = "ok" if get_storage().health() else "unavailable"
    except Exception:
        result["storage"] = "unavailable"
    return result


def metrics_text():
    lines = ["# HELP petmind_http_requests_total HTTP requests", "# TYPE petmind_http_requests_total counter"]
    for (method, path, code), value in sorted(REQUESTS.items()):
        safe_path = path.replace('"', '')
        lines.append('petmind_http_requests_total{method="%s",path="%s",status="%s"} %s' % (method, safe_path, code, value))
    return "\n".join(lines) + "\n"
