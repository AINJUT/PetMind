"""Regression coverage for the single-origin proxy and tolerant cat forms."""
from __future__ import annotations

import importlib.util
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from petmind.database import Base, engine
from petmind.main import app


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def api_client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as client:
        yield client


def _guest_headers(client):
    response = client.post("/api/v1/sessions/guest")
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_cat_crud_accepts_blank_optional_form_values_and_persists(api_client):
    headers = _guest_headers(api_client)
    created = api_client.post("/api/v1/cats", headers=headers, json={
        "name": "  团子  ", "sex": "", "birth_date": "", "age_months": "3.0",
        "breed": "  布偶猫  ", "coat_color": " ", "coat_length": "",
        "neutered": "未知", "weight_kg": "3.25", "chronic_conditions": " ",
        "recent_surgery_note": " ",
    })
    assert created.status_code == 201, created.text
    cat = created.json()
    assert cat["name"] == "团子"
    assert cat["sex"] == "unknown"
    assert cat["birth_date"] is None
    assert cat["age_months"] == 3
    assert cat["breed"] == "布偶猫"
    assert cat["coat_color"] is None
    assert cat["weight_kg"] == "3.25"

    updated = api_client.patch(f"/api/v1/cats/{cat['id']}", headers=headers, json={
        "birth_date": "", "age_months": 0, "breed": "中华田园猫",
        "coat_color": "", "coat_length": "", "weight_kg": "4.75",
        "chronic_conditions": "", "recent_surgery_note": "", "sex": "女孩子",
        "neutered": "已绝育",
    })
    assert updated.status_code == 200, updated.text
    saved = updated.json()
    assert saved["age_months"] == 0
    assert saved["breed"] == "中华田园猫"
    assert saved["sex"] == "female"
    assert saved["neutered"] is True
    assert saved["weight_kg"] == "4.75"
    assert saved["coat_color"] is None
    assert saved["recent_surgery"] is None

    reloaded = api_client.get("/api/v1/cats", headers=headers)
    assert reloaded.status_code == 200
    assert reloaded.json() == [saved]

    preflight = api_client.options("/api/v1/cats", headers={
        "Origin": "http://192.168.50.23:5173",
        "Access-Control-Request-Method": "POST",
    })
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://192.168.50.23:5173"


class _StubAPI(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _discard_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length:
            self.rfile.read(length)

    def _json(self, payload, status=200, location=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/v1/capabilities"):
            self._json({"api": "ok", "media": f"http://127.0.0.1:{self.server.server_port}/api/v1/media/x"})
        elif self.path in {"/health", "/api/v1/health"}:
            self._json({"status": "ok"})
        else:
            self._json({"detail": "not found"}, 404)

    def do_POST(self):
        self._discard_body()
        if self.path in {"/api/v1/sessions/guest", "/api/v1/auth/guests"}:
            self._json({"access_token": "guest-token"}, 201)
        elif self.path == "/api/v1/cats":
            self._json({"id": "cat-1", "name": "中华田园猫"}, 201, f"http://127.0.0.1:{self.server.server_port}/created")
        else:
            self._json({"detail": "not found"}, 404)

    def do_PUT(self):
        self._discard_body()
        if self.path.startswith("/api/v1/media/"):
            self._json({"status": "uploaded"})
        else:
            self._json({"detail": "not found"}, 404)

    def do_PATCH(self):
        self._discard_body()
        self._json({"status": "patched"})

    def do_DELETE(self):
        self._json({}, 204)

    def do_OPTIONS(self):
        self._json({"status": "options"})

    def do_HEAD(self):
        self._json({})


@pytest.fixture
def same_origin_proxy(monkeypatch):
    # A broken environment proxy must not intercept the proxy's local API hop.
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    api_server = ThreadingHTTPServer(("127.0.0.1", 0), _StubAPI)
    api_thread = threading.Thread(target=api_server.serve_forever, daemon=True)
    api_thread.start()

    spec = importlib.util.spec_from_file_location("serve_web_same_origin", ROOT / "scripts" / "serve_web.py")
    web = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(web)
    web_server = web.PetMindProxyServer(("127.0.0.1", 0), web.make_handler(api_server.server_port), api_server.server_port)
    web_thread = threading.Thread(target=web_server.serve_forever, daemon=True)
    web_thread.start()
    try:
        yield f"http://127.0.0.1:{web_server.server_port}"
    finally:
        web_server.shutdown()
        web_server.server_close()
        web_thread.join(timeout=3)
        api_server.shutdown()
        api_server.server_close()
        api_thread.join(timeout=3)


def test_same_origin_proxy_forwards_api_rewrites_urls_and_ignores_http_proxy(same_origin_proxy):
    forwarded = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "demo.example.cn"}
    with httpx.Client(trust_env=False) as client:
        page = client.get(same_origin_proxy + "/")
        assert page.status_code == 200
        assert 'window.PETMIND_API_BASE = "";' in page.text

        capabilities = client.get(same_origin_proxy + "/api/v1/capabilities", headers=forwarded)
        assert capabilities.status_code == 200
        assert capabilities.json()["media"].startswith("https://demo.example.cn/")

        guest = client.post(same_origin_proxy + "/api/v1/auth/guests", headers=forwarded)
        assert guest.status_code == 201
        created = client.post(same_origin_proxy + "/api/v1/cats", headers=forwarded, json={"name": "咪咪"})
        assert created.status_code == 201
        assert created.headers["location"].startswith("https://demo.example.cn/")
        uploaded = client.put(same_origin_proxy + "/api/v1/media/m-1/content", content=b"photo")
        assert uploaded.status_code == 200
        assert client.get(same_origin_proxy + "/health").json() == {"status": "ok"}


def test_api_client_keeps_explicit_empty_same_origin_base():
    source = (ROOT / "api-client.js").read_text(encoding="utf-8")
    assert "window.PETMIND_API_BASE === undefined || window.PETMIND_API_BASE === null" in source
    assert "return this.baseURL + (path.startsWith(\"/\") ? path : `/${path}`);" in source
    assert "AbortController" in source
    assert "window.PETMIND_API_BASE || defaultBase" not in source
