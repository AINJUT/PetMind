#!/usr/bin/env python3
"""Real-Chrome CDP + Real-Backend Commercial Acceptance Gate for PetMind.

Stdlib-only (includes a self-contained RFC 6455 WebSocket client and PNG generator,
requiring zero extra pip packages beyond the project Python environment).

Verifies every commercial user journey at BOTH 390x844 (mobile) and 1440x900 (desktop):
  1. Cold load < 5s, never stuck on "正在准备" or showing "无法连接服务".
  2. Inline cat creation on 观察: name + breed chip + age -> human-age analogy ("人类")
     & warm commentary visibly render -> Save -> persists across Page.reload.
  3. 我的: "+ 添加猫咪" -> create 2nd senior cat (age 12 -> ~64岁 human-age analogy) ->
     both cats listed -> edit 1st cat weight & save -> persists across reload.
  4. 观察: solid non-cat image rejected by real SSD quality gate with recapture tips;
     real no_pain & real pain cat photos complete pain-v3 inference, render non-blank
     48-landmark #auto-face-canvas, with ZERO "流程演示" copy.
  5. 记录: real trend SVG points + day-grouped history rows across 7日 / 30日 / 90日 / 全部.
  6. 我的: live pain-v3 + CUDA model status with zero "—" dashes.
  7. Global red-team invariants: 0 console errors, 0 uncaught JS exceptions,
     0 failed / 4xx / 5xx network requests, 0 horizontal overflow at both viewports.
"""
from __future__ import annotations

import argparse
import base64
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
import zlib


DEFAULT_BASE_URL = "http://127.0.0.1:5173"
DEFAULT_DATASET_DIR = r"C:\Users\ebisu\AppData\Local\Temp\petmind-datasets\cat-pain-coco\valid"
DEFAULT_OUT_DIR = "artifacts/e2e-commercial-gate"


def parse_human_age(text: str) -> int | None:
    """Return the human-age analogy rendered by the profile form.

    The form deliberately includes the cat's chronological age in the same
    sentence (for example ``人类年龄小惊喜 · 12 岁 | 相当于人类约 64 岁``).
    Prefer the number immediately following the human-age wording, otherwise
    the senior-cat gate can incorrectly read the cat's own age (12) as 64.
    """
    primary = re.search(r"(?:相当于)?人类[约大约\s]*(\d+)", text)
    if primary:
        return int(primary.group(1))
    # Keep a small compatibility fallback for wording variants while retaining
    # the primary, human-age-specific match above.
    fallback = re.search(r"(?:约|大约)\s*(\d+)\s*岁[^\n|]{0,24}人类", text)
    return int(fallback.group(1)) if fallback else None


# ---------------------------------------------------------------------------
# Pure-Stdlib Minimal PNG Generator (for non-cat solid image quality-gate test)
# ---------------------------------------------------------------------------


def write_solid_png(path: Path, width: int = 480, height: int = 360, rgb: tuple[int, int, int] = (232, 224, 212)) -> Path:
    """Create a valid RGB PNG filled with a solid color using stdlib zlib only."""
    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b]) * width
    raw = row * height

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


# ---------------------------------------------------------------------------
# Pure-Stdlib RFC 6455 WebSocket Client for Chrome DevTools Protocol (CDP)
# ---------------------------------------------------------------------------


class SimpleWebSocket:
    """Minimal thread-safe RFC 6455 client supporting large CDP frames & events."""

    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        parts = urlsplit(ws_url)
        if parts.scheme != "ws":
            raise ValueError(f"Only ws:// CDP endpoints are supported, got: {ws_url}")
        host = parts.hostname or "127.0.0.1"
        port = parts.port or 80
        path = parts.path + (f"?{parts.query}" if parts.query else "")

        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        self._send_lock = threading.Lock()
        self._closed = False

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._sock.sendall(req)

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("EOF during WebSocket handshake")
            buf += chunk
        header_raw, self._extra = buf.split(b"\r\n\r\n", 1)
        status_line = header_raw.split(b"\r\n", 1)[0].decode("latin-1")
        if " 101 " not in status_line:
            raise ConnectionError(f"WebSocket handshake rejected: {status_line}")

        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected_accept.encode("ascii") not in header_raw:
            raise ConnectionError("Invalid Sec-WebSocket-Accept from CDP server")

        self._sock.settimeout(None)

    def _recv_exact(self, n: int) -> bytes:
        chunks: list[bytes] = []
        if self._extra:
            take = self._extra[:n]
            self._extra = self._extra[n:]
            chunks.append(take)
            n -= len(take)
        while n > 0:
            data = self._sock.recv(min(n, 65536))
            if not data:
                raise EOFError("WebSocket closed")
            chunks.append(data)
            n -= len(data)
        return b"".join(chunks)

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            if not self._closed:
                self._sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exact(8))[0]
            mask_key = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length) if length else b""
            if masked:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                self.close()
                raise EOFError("WebSocket close frame received")
            if opcode == 0x9:  # Ping -> Pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            fragments.append(payload)
            if fin:
                return b"".join(fragments).decode("utf-8", errors="replace")

    def close(self) -> None:
        with self._send_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass


class CDPSession:
    """Thread-safe Chrome DevTools Protocol client with live event capture."""

    def __init__(self, ws_url: str) -> None:
        self._ws = SimpleWebSocket(ws_url)
        self._next_id = 0
        self._lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._handlers: dict[str, list[Callable[[dict[str, Any]], None]]] = {}
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def on(self, method: str, callback: Callable[[dict[str, Any]], None]) -> None:
        self._handlers.setdefault(method, []).append(callback)

    def _read_loop(self) -> None:
        try:
            while True:
                raw = self._ws.recv_text()
                msg = json.loads(raw)
                if "id" in msg:
                    msg_id = msg["id"]
                    with self._lock:
                        entry = self._pending.pop(msg_id, None)
                    if entry:
                        ev, box = entry
                        box["msg"] = msg
                        ev.set()
                elif "method" in msg:
                    method = msg["method"]
                    params = msg.get("params") or {}
                    for cb in list(self._handlers.get(method, [])):
                        try:
                            cb(params)
                        except Exception:
                            pass
        except Exception:
            with self._lock:
                for ev, box in self._pending.values():
                    box["error"] = "CDP connection closed"
                    ev.set()
                self._pending.clear()

    def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
            self._pending[msg_id] = (ev, box)
        self._ws.send_text(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        if not ev.wait(timeout):
            with self._lock:
                self._pending.pop(msg_id, None)
            raise TimeoutError(f"CDP command timed out after {timeout}s: {method}")
        if "error" in box:
            raise RuntimeError(box["error"])
        msg = box["msg"]
        if "error" in msg:
            raise RuntimeError(f"CDP error in {method}: {msg['error']}")
        return msg.get("result") or {}

    def eval_js(self, expression: str, *, await_promise: bool = False, timeout: float = 20.0) -> Any:
        res = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
            timeout=timeout,
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            desc = (details.get("exception") or {}).get("description") or details.get("text") or str(details)
            raise RuntimeError(f"JS exception: {desc}")
        return (res.get("result") or {}).get("value")

    def screenshot(self, path: Path) -> None:
        res = self.send("Page.captureScreenshot", {"format": "png", "fromSurface": True}, timeout=25.0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(res["data"]))

    def upload_file(self, selector: str, file_path: Path) -> None:
        doc = self.send("DOM.getDocument", {"depth": -1})
        node = self.send("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": selector})
        node_id = node.get("nodeId") or 0
        if not node_id:
            raise RuntimeError(f"File input selector not found in DOM: {selector}")
        self.send("DOM.setFileInputFiles", {"nodeId": node_id, "files": [str(file_path.resolve())]})

    def close(self) -> None:
        self._ws.close()


# ---------------------------------------------------------------------------
# Chrome Process Launcher & Dataset Discovery
# ---------------------------------------------------------------------------


def find_browser_binary(explicit: str = "") -> Path:
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("PETMIND_CHROME"):
        candidates.append(os.environ["PETMIND_CHROME"])
    candidates.extend(
        [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/usr/bin/google-chrome",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
        ]
    )
    for cand in candidates:
        if cand and Path(cand).is_file():
            return Path(cand)
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise FileNotFoundError("Chrome/Chromium/Edge executable not found; pass --chrome <path>")


def _http_get_json(url: str, timeout: float = 5.0) -> Any:
    opener = build_opener(ProxyHandler({}))
    req = Request(url, headers={"User-Agent": "PetMind-E2E-Gate/1.0"})
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_dataset_dir(requested: Path) -> Path:
    """Resolve COCO valid dataset directory, handling nested RoboFlow exports cleanly."""
    candidates = [
        requested,
        requested.parent / "cat pain.v1i.coco" / "valid",
        requested / "valid",
        requested / "cat pain.v1i.coco" / "valid",
    ]
    for cand in candidates:
        if (cand / "_annotations.coco.json").is_file():
            return cand
    search_root = requested if requested.is_dir() else requested.parent
    if search_root.is_dir():
        for ann in sorted(search_root.rglob("_annotations.coco.json")):
            if ann.parent.name.lower() == "valid" and "__macosx" not in str(ann).lower():
                return ann.parent
        for ann in sorted(search_root.rglob("_annotations.coco.json")):
            if "__macosx" not in str(ann).lower():
                return ann.parent
    raise FileNotFoundError(
        f"COCO dataset with _annotations.coco.json not found near: {requested}"
    )


def load_labeled_cat_photos(dataset_dir: Path) -> dict[str, list[Path]]:
    """Load real no_pain and pain cat photos sorted by larger bounding-box clarity first."""
    ann_path = dataset_dir / "_annotations.coco.json"
    data = json.loads(ann_path.read_text(encoding="utf-8"))
    cat_names = {c["id"]: str(c["name"]).strip().lower() for c in data.get("categories", [])}
    images = {img["id"]: img for img in data.get("images", [])}

    scored: dict[str, list[tuple[float, Path]]] = {"no_pain": [], "pain": []}
    seen: set[tuple[str, str]] = set()
    for ann in data.get("annotations", []):
        label = cat_names.get(ann.get("category_id"), "")
        if label not in scored:
            continue
        img = images.get(ann.get("image_id"))
        if not img:
            continue
        fname = img.get("file_name", "")
        fpath = dataset_dir / fname
        if not fpath.is_file() or (label, fname) in seen:
            continue
        seen.add((label, fname))
        bbox = ann.get("bbox") or [0, 0, 0, 0]
        w = max(1, int(img.get("width") or 1))
        h = max(1, int(img.get("height") or 1))
        area_ratio = (float(bbox[2]) * float(bbox[3])) / float(w * h)
        # Prefer medium-large clear frontal faces (area ratio around 0.25-0.65) and larger files
        file_kb = fpath.stat().st_size / 1024.0
        rank = (1.0 - abs(area_ratio - 0.35)) * 100.0 + min(file_kb, 120.0) * 0.2
        scored[label].append((rank, fpath))

    return {
        label: [p for _, p in sorted(items, key=lambda t: t[0], reverse=True)]
        for label, items in scored.items()
    }


def wait_until(predicate: Callable[[], Any], *, timeout: float = 15.0, interval: float = 0.2, desc: str = "condition") -> Any:
    deadline = time.monotonic() + timeout
    last_exc: Exception | None = None
    while time.monotonic() < deadline:
        try:
            val = predicate()
            if val:
                return val
        except Exception as exc:
            last_exc = exc
        time.sleep(interval)
    detail = f" (last error: {last_exc})" if last_exc else ""
    raise TimeoutError(f"Timed out after {timeout:.1f}s waiting for {desc}{detail}")


# ---------------------------------------------------------------------------
# Gate Result Models
# ---------------------------------------------------------------------------


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclass
class ViewportReport:
    viewport: str
    width: int
    height: int
    mobile: bool
    passed: bool = False
    checks: list[CheckResult] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    js_exceptions: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    http_errors: list[str] = field(default_factory=list)
    overflow_events: list[str] = field(default_factory=list)
    demo_copy_hits: list[str] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Core Viewport Test Runner
# ---------------------------------------------------------------------------


def run_viewport_gate(
    *,
    chrome_bin: Path,
    base_url: str,
    width: int,
    height: int,
    mobile: bool,
    photos: dict[str, list[Path]],
    solid_png: Path,
    out_dir: Path,
    analysis_timeout: float,
) -> ViewportReport:
    vp_tag = f"{width}x{height}"
    vp_dir = out_dir / vp_tag
    vp_dir.mkdir(parents=True, exist_ok=True)
    report = ViewportReport(viewport=vp_tag, width=width, height=height, mobile=mobile)

    def record(name: str, ok: bool, detail: str) -> None:
        report.checks.append(CheckResult(name=name, passed=ok, detail=detail))
        mark = "PASS" if ok else "FAIL"
        print(f"  [{vp_tag}] [{mark}] {name}: {detail}", flush=True)

    profile_dir = Path(tempfile.mkdtemp(prefix=f"petmind-cdp-{vp_tag}-"))
    chrome_args = [
        str(chrome_bin),
        "--headless=new",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-gpu",
        "--no-proxy-server",
        f"--window-size={width},{height}",
        "--remote-debugging-port=0",
        f"--user-data-dir={profile_dir}",
        "about:blank",
    ]
    proc = subprocess.Popen(chrome_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cdp: CDPSession | None = None

    try:
        port_file = profile_dir / "DevToolsActivePort"
        port = wait_until(
            lambda: int(port_file.read_text(encoding="utf-8").splitlines()[0]) if port_file.is_file() else 0,
            timeout=15.0,
            desc="Chrome DevToolsActivePort",
        )
        tab = wait_until(
            lambda: next(
                (t for t in _http_get_json(f"http://127.0.0.1:{port}/json/list") if t.get("type") == "page"),
                None,
            ),
            timeout=10.0,
            desc="Chrome page target",
        )
        cdp = CDPSession(tab["webSocketDebuggerUrl"])

        req_urls: dict[str, str] = {}

        def on_console(p: dict[str, Any]) -> None:
            if p.get("type") == "error":
                args_txt = " ".join(str(a.get("value") or a.get("description") or "") for a in p.get("args", []))
                report.console_errors.append(args_txt.strip() or "console.error")

        def on_exception(p: dict[str, Any]) -> None:
            d = p.get("exceptionDetails") or {}
            msg = (d.get("exception") or {}).get("description") or d.get("text") or "uncaught exception"
            report.js_exceptions.append(str(msg))

        def on_log(p: dict[str, Any]) -> None:
            entry = p.get("entry") or {}
            if entry.get("level") == "error":
                report.console_errors.append(f"{entry.get('source', 'log')}: {entry.get('text', '')}")

        def on_req_sent(p: dict[str, Any]) -> None:
            rid = p.get("requestId")
            url = (p.get("request") or {}).get("url", "")
            if rid:
                req_urls[rid] = url

        def on_resp(p: dict[str, Any]) -> None:
            resp = p.get("response") or {}
            status = int(resp.get("status") or 0)
            url = resp.get("url") or req_urls.get(p.get("requestId", ""), "")
            if status >= 400:
                report.http_errors.append(f"HTTP {status} {url}")

        def on_failed(p: dict[str, Any]) -> None:
            if p.get("canceled"):
                return
            url = req_urls.get(p.get("requestId", ""), "")
            err_txt = p.get("errorText") or "loadingFailed"
            report.failed_requests.append(f"{err_txt} {url}")

        cdp.on("Runtime.consoleAPICalled", on_console)
        cdp.on("Runtime.exceptionThrown", on_exception)
        cdp.on("Log.entryAdded", on_log)
        cdp.on("Network.requestWillBeSent", on_req_sent)
        cdp.on("Network.responseReceived", on_resp)
        cdp.on("Network.loadingFailed", on_failed)

        for domain in ("Page", "Runtime", "DOM", "Network", "Log"):
            cdp.send(f"{domain}.enable")

        cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": 2 if mobile else 1,
                "mobile": mobile,
            },
        )
        if mobile:
            cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})

        def snap(filename: str) -> None:
            target = vp_dir / filename
            cdp.screenshot(target)
            report.screenshots.append(str(target))

        def audit_screen(label: str) -> None:
            info = cdp.eval_js(
                """(() => {
                    const sw = document.documentElement.scrollWidth;
                    const iw = window.innerWidth;
                    const text = document.body ? document.body.innerText : "";
                    return { sw, iw, overflow: sw > iw + 1, hasDemo: text.includes("流程演示") };
                })()"""
            )
            if info.get("overflow"):
                report.overflow_events.append(f"{label}: scrollWidth={info['sw']} > innerWidth={info['iw']}")
            if info.get("hasDemo"):
                report.demo_copy_hits.append(f"{label}: found '流程演示' in page text")

        def click_visible(selector: str, text_contains: str = "") -> bool:
            js = f"""(() => {{
                const nodes = Array.from(document.querySelectorAll({json.dumps(selector)}));
                const matchText = {json.dumps(text_contains)};
                const visible = nodes.filter(el => {{
                    const st = getComputedStyle(el);
                    if (st.display === "none" || st.visibility === "hidden" || Number(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return false;
                    if (matchText && !(el.innerText || el.textContent || "").includes(matchText)) return false;
                    return true;
                }});
                if (!visible.length) return false;
                visible[0].scrollIntoView({{block: "center"}});
                visible[0].click();
                return true;
            }})()"""
            return bool(cdp.eval_js(js))

        def set_input_value(selector: str, value: str) -> bool:
            js = f"""(() => {{
                const el = document.querySelector({json.dumps(selector)});
                if (!el) return false;
                el.focus();
                el.value = {json.dumps(value)};
                el.dispatchEvent(new Event("input", {{bubbles: true}}));
                el.dispatchEvent(new Event("change", {{bubbles: true}}));
                return true;
            }})()"""
            return bool(cdp.eval_js(js))

        def enter_age(years: int) -> str:
            """Fill age input resiliently whether form uses years, months, or birth date."""
            js = f"""((years) => {{
                const form = document.querySelector("#profile-form") || document;
                const byYears = form.querySelector('input[name="age_years"], input[name="age"], input[data-age-years]');
                if (byYears) {{
                    byYears.focus();
                    byYears.value = String(years);
                    byYears.dispatchEvent(new Event("input", {{bubbles: true}}));
                    byYears.dispatchEvent(new Event("change", {{bubbles: true}}));
                    return "age_years=" + years;
                }}
                const byMonths = form.querySelector('input[name="age_months"]');
                if (byMonths) {{
                    const labelText = (byMonths.closest("label")?.innerText || byMonths.placeholder || "");
                    const isYearsUnit = /岁|年/.test(labelText) && !/月/.test(labelText);
                    const val = isYearsUnit ? String(years) : String(years * 12);
                    byMonths.focus();
                    byMonths.value = val;
                    byMonths.dispatchEvent(new Event("input", {{bubbles: true}}));
                    byMonths.dispatchEvent(new Event("change", {{bubbles: true}}));
                    return "age_months=" + val;
                }}
                const byBirth = form.querySelector('input[name="birth"], input[name="birth_date"]');
                if (byBirth) {{
                    const d = new Date();
                    d.setFullYear(d.getFullYear() - years);
                    const iso = d.toISOString().slice(0, 10);
                    byBirth.value = iso;
                    byBirth.dispatchEvent(new Event("input", {{bubbles: true}}));
                    byBirth.dispatchEvent(new Event("change", {{bubbles: true}}));
                    return "birth=" + iso;
                }}
                return "";
            }})({years})"""
            return str(cdp.eval_js(js) or "")

        def tap_breed_chip() -> str:
            js = """(() => {
                const known = ["中华田园猫","橘猫","英短","英国短毛猫","美短","美国短毛猫","布偶","布偶猫","三花","狸花","暹罗","金渐层","银渐层","加菲","无毛猫","奶牛猫"];
                const root = document.querySelector("#profile-form") || document.querySelector(".pm-onboard") || document;
                const direct = Array.from(root.querySelectorAll("[data-breed], [data-pick-breed], .pm-breed-chip, .pm-chip"));
                const allBtns = Array.from(root.querySelectorAll("button"));
                const byText = allBtns.filter(b => known.some(k => (b.innerText || b.textContent || "").includes(k)));
                const pool = (direct.length ? direct : byText).filter(el => {
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                });
                if (!pool.length) return "";
                const target = pool[0];
                target.scrollIntoView({block: "center"});
                target.click();
                return (target.dataset.breed || target.innerText || target.textContent || "").trim();
            })()"""
            return str(cdp.eval_js(js) or "")

        # ===================================================================
        # FLOW 1: Cold load < 5s, never stuck on "正在准备" / "无法连接服务"
        # ===================================================================
        t_nav = time.monotonic()
        cdp.send("Page.navigate", {"url": base_url})

        def page_ready() -> dict[str, Any] | None:
            st = cdp.eval_js(
                """(() => {
                    const txt = document.body ? document.body.innerText : "";
                    const hasForm = !!document.querySelector("#profile-form");
                    const hasPhoto = !!document.querySelector("#photo");
                    const loading = txt.includes("正在准备");
                    const failed = txt.includes("无法连接服务");
                    if (failed) return { ready: false, failed: true, loading, txt: txt.slice(0, 200) };
                    if (!loading && (hasForm || hasPhoto)) return { ready: true, failed: false, hasForm, hasPhoto };
                    return null;
                })()"""
            )
            return st

        load_state = wait_until(page_ready, timeout=10.0, interval=0.15, desc="initial page readiness")
        load_sec = time.monotonic() - t_nav
        load_ok = bool(load_state.get("ready")) and not load_state.get("failed") and load_sec < 5.0
        record(
            "1_cold_load_under_5s",
            load_ok,
            f"loaded in {load_sec:.2f}s (form={load_state.get('hasForm')}, photo={load_state.get('hasPhoto')}, failed={load_state.get('failed')})",
        )
        audit_screen("01_cold_load")
        snap("01_onboarding.png")
        if not load_ok:
            raise RuntimeError(f"Initial load failed: {load_state}")

        # ===================================================================
        # FLOW 2: Inline cat creation on 观察 + breed chip + human-age + reload
        # ===================================================================
        cat1_name = "橘子" if mobile else "年糕"
        assert set_input_value('#profile-form input[name="name"]', cat1_name), "Failed to fill cat 1 name"
        picked_breed = tap_breed_chip()
        age_method_1 = enter_age(3)
        time.sleep(0.35)

        human_age_1 = cdp.eval_js(
            """(() => {
                const txt = document.body ? document.body.innerText : "";
                const hasHuman = txt.includes("人类");
                const lines = txt.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                const matchLines = lines.filter(l => l.includes("人类") || /约\\s*\\d+\\s*岁/.test(l) || /相当于/.test(l));
                const snippet = matchLines.join(" | ").slice(0, 180);
                const hasAgeNum = /\\d+\\s*岁/.test(snippet) || /人类[^\\n]{0,20}\\d+/.test(txt);
                const hasWarmCommentary = snippet.length >= 12 || lines.some(l => l.includes("人类") && l.length >= 12);
                return { hasHuman, hasAgeNum, hasWarmCommentary, snippet };
            })()"""
        )
        record(
            "2a_inline_create_breed_and_human_age",
            bool(picked_breed) and bool(age_method_1) and bool(human_age_1.get("hasHuman")) and bool(human_age_1.get("hasAgeNum")),
            f"breed='{picked_breed}', {age_method_1}, human_age={human_age_1.get('snippet')!r}",
        )
        audit_screen("02_inline_create_human_age")
        snap("02_inline_create_human_age.png")

        assert click_visible('#profile-form button[type="submit"]'), "Failed to click inline save button"
        wait_until(
            lambda: cdp.eval_js(
                f"Boolean(document.querySelector('#photo') && document.body.innerText.includes({json.dumps(cat1_name)}))"
            ),
            timeout=10.0,
            desc="cat 1 saved and capture view rendered",
        )

        # Verify persistence across Page.reload
        cdp.send("Page.reload", {"ignoreCache": False})
        wait_until(
            lambda: cdp.eval_js(
                f"Boolean(!document.body.innerText.includes('正在准备') && !document.body.innerText.includes('无法连接服务') && document.querySelector('#photo') && document.body.innerText.includes({json.dumps(cat1_name)}))"
            ),
            timeout=10.0,
            desc="cat 1 persisted after Page.reload",
        )
        record("2b_cat1_persists_across_reload", True, f"'{cat1_name}' persisted across Page.reload")
        audit_screen("03_after_reload")
        snap("03_after_reload_persisted.png")

        # ===================================================================
        # FLOW 3: 我的 -> + 添加猫咪 (senior age 12 -> ~64岁) -> edit 1st cat weight
        # ===================================================================
        assert click_visible('[data-go="me"]'), "Failed to navigate to 我的"
        wait_until(
            lambda: cdp.eval_js("Boolean(document.querySelector('[data-go=\"new-cat\"]') || document.body.innerText.includes('添加猫咪'))"),
            timeout=8.0,
            desc="我的 page loaded",
        )
        assert click_visible('[data-go="new-cat"]') or click_visible("button", "添加猫咪"), "Failed to click + 添加猫咪"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#profile-form'))"), timeout=8.0, desc="new cat profile form")

        cat2_name = "汤圆"
        assert set_input_value('#profile-form input[name="name"]', cat2_name), "Failed to fill senior cat name"
        tap_breed_chip()
        age_method_2 = enter_age(12)
        time.sleep(0.35)

        senior_age_info = cdp.eval_js(
            """(() => {
                const txt = document.body ? document.body.innerText : "";
                const hasHuman = txt.includes("人类");
                const lines = txt.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                const matchLines = lines.filter(l => l.includes("人类") || /6[0-8]\\s*岁/.test(l) || /老年|熟龄|高龄|相当于/.test(l));
                const snippet = matchLines.join(" | ").slice(0, 200);
                return { hasHuman, text: txt, snippet };
            })()"""
        )
        parsed_senior = parse_human_age(str(senior_age_info.get("text") or ""))
        senior_ok = bool(senior_age_info.get("hasHuman")) and (parsed_senior is not None and 60 <= parsed_senior <= 68)
        record(
            "3a_senior_cat_human_age_64",
            senior_ok,
            f"{age_method_2}, parsedAge={parsed_senior}, snippet={senior_age_info.get('snippet')!r}",
        )
        audit_screen("04_senior_cat_form")
        snap("04_senior_cat_human_age.png")

        assert click_visible('#profile-form button[type="submit"]'), "Failed to submit 2nd cat"
        wait_until(
            lambda: cdp.eval_js(
                f"Boolean(document.body.innerText.includes({json.dumps(cat2_name)}) && !document.querySelector('#profile-form'))"
            ),
            timeout=10.0,
            desc="2nd cat saved",
        )
        # Ensure we are on 我的 to verify both cats are listed
        if not cdp.eval_js("Boolean(document.querySelector('[data-page=\"me\"]'))"):
            assert click_visible('[data-go="me"]'), "Failed to return to 我的"
        wait_until(
            lambda: cdp.eval_js(
                f"Boolean(document.body.innerText.includes({json.dumps(cat1_name)}) && document.body.innerText.includes({json.dumps(cat2_name)}))"
            ),
            timeout=8.0,
            desc="both cats listed on 我的",
        )
        record("3b_both_cats_listed_on_me", True, f"Both '{cat1_name}' and '{cat2_name}' visible on 我的")
        audit_screen("05_me_two_cats")
        snap("05_me_two_cats.png")

        # Edit 1st cat weight -> 4.6 kg -> save -> reload -> verify persistence
        clicked_edit = cdp.eval_js(
            f"""(() => {{
                const items = Array.from(document.querySelectorAll(".pm-list__item, li, .pm-card"));
                for (const item of items) {{
                    if ((item.innerText || "").includes({json.dumps(cat1_name)})) {{
                        const btn = item.querySelector("[data-edit-cat]");
                        if (btn) {{ btn.click(); return true; }}
                    }}
                }}
                const fallback = document.querySelector("[data-edit-cat]");
                if (fallback) {{ fallback.click(); return true; }}
                return false;
            }})()"""
        )
        assert clicked_edit, f"Failed to click edit button for {cat1_name}"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#profile-form'))"), timeout=8.0, desc="edit cat 1 form")
        weight_set = set_input_value('#profile-form input[name="weight"]', "4.6") or set_input_value(
            '#profile-form input[name="weight_kg"]', "4.6"
        )
        assert weight_set, "Weight input not found on edit cat form"
        assert click_visible('#profile-form button[type="submit"]'), "Failed to save edited cat 1"
        wait_until(
            lambda: cdp.eval_js("Boolean(!document.querySelector('#profile-form'))"),
            timeout=10.0,
            desc="profile form closed after editing weight",
        )

        # Reload and reopen cat 1 edit form to verify backend persistence of weight 4.6
        cdp.send("Page.reload", {"ignoreCache": False})
        wait_until(lambda: cdp.eval_js("Boolean(!document.body.innerText.includes('正在准备'))"), timeout=10.0, desc="post-edit reload")
        assert click_visible('[data-go="me"]'), "Failed to open 我的 after reload"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('[data-edit-cat]'))"), timeout=8.0, desc="cat list after reload")
        cdp.eval_js(
            f"""(() => {{
                const items = Array.from(document.querySelectorAll(".pm-list__item, li, .pm-card"));
                for (const item of items) {{
                    if ((item.innerText || "").includes({json.dumps(cat1_name)})) {{
                        const btn = item.querySelector("[data-edit-cat]");
                        if (btn) {{ btn.click(); return true; }}
                    }}
                }}
                return false;
            }})()"""
        )
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#profile-form'))"), timeout=8.0, desc="reopened cat 1 edit form")
        persisted_weight = cdp.eval_js(
            """(() => {
                const el = document.querySelector('#profile-form input[name="weight"], #profile-form input[name="weight_kg"]');
                return el ? String(el.value) : "";
            })()"""
        )
        weight_ok = persisted_weight.strip() in ("4.6", "4.60")
        record("3c_edit_cat1_weight_persists", weight_ok, f"persisted weight='{persisted_weight}' (expected '4.6')")
        audit_screen("06_edit_weight_persisted")
        snap("06_edit_weight_persisted.png")

        # ===================================================================
        # FLOW 4: 观察 -> solid image SSD reject + real no_pain & pain pain-v3
        # ===================================================================
        assert click_visible('[data-go="today"]'), "Failed to switch back to 观察"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#photo'))"), timeout=8.0, desc="观察 capture view")

        # 4a. Solid non-cat image rejected by real SSD quality gate
        cdp.upload_file("#photo", solid_png)
        reject_state = wait_until(
            lambda: cdp.eval_js(
                """(() => {
                    if (document.querySelector(".pm-quality-loading")) return null;
                    const txt = document.body.innerText || "";
                    const hasAnalyze = !!document.querySelector("#analyze");
                    const hasRetry = txt.includes("重新拍摄") || txt.includes("重拍");
                    const hasTips = txt.includes("猫脸") || txt.includes("未通过") || txt.includes("正脸");
                    if (!hasAnalyze && hasRetry && hasTips) {
                        return { rejected: true, hasAnalyze, hasRetry, hasTips, snippet: txt.slice(0, 300) };
                    }
                    if (hasAnalyze) {
                        return { rejected: false, hasAnalyze, hasRetry, hasTips, snippet: txt.slice(0, 300) };
                    }
                    return null;
                })()"""
            ),
            timeout=25.0,
            desc="SSD quality gate response for solid non-cat image",
        )
        record(
            "4a_ssd_quality_gate_rejects_non_cat",
            bool(reject_state.get("rejected")),
            f"rejected={reject_state.get('rejected')}, analyze_shown={reject_state.get('hasAnalyze')}",
        )
        audit_screen("07_quality_gate_reject")
        snap("07_quality_gate_reject.png")

        analyzing_stability: list[dict[str, Any]] = []

        def start_analyzing_stability_observer() -> None:
            """Watch the real DOM before clicking Analyze, without app hooks.

            Polling used to call a full-page render on each status update.  A
            screenshot cannot reliably expose that flicker, so this observer
            retains the first analyzing-card node and rejects replacements
            while the browser makes GET /analyses/<id> polling requests.
            """
            installed = cdp.eval_js(
                """(() => {
                    const prior = window.__petmindAnalyzingDomStability;
                    if (prior?.observer) prior.observer.disconnect();
                    const app = document.querySelector("#app");
                    if (!app) return false;
                    const tracker = {
                        observer: null, current: null, everMounted: false,
                        mounts: 0, remounts: 0, replacements: 0,
                        observedMutations: 0, pollRequests: 0,
                        originalFetch: window.fetch,
                    };
                    const sample = () => {
                        const next = app.querySelector(".pm-analyzing-card");
                        if (next) {
                            if (!tracker.current) {
                                if (tracker.everMounted) tracker.remounts += 1;
                                tracker.everMounted = true;
                                tracker.mounts += 1;
                                tracker.current = next;
                            } else if (tracker.current !== next) {
                                tracker.replacements += 1;
                                tracker.remounts += 1;
                                tracker.mounts += 1;
                                tracker.current = next;
                            }
                        } else if (tracker.current) {
                            // A terminal-result transition may legitimately
                            // remove the card; only a later mount is a remount.
                            tracker.current = null;
                        }
                    };
                    tracker.observer = new MutationObserver(() => {
                        tracker.observedMutations += 1;
                        sample();
                    });
                    tracker.observer.observe(app, {childList: true, subtree: true});
                    window.fetch = function(input, init) {
                        const raw = typeof input === "string" ? input : (input && input.url) || "";
                        const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
                        if (method === "GET" && /\\/api\\/v1\\/analyses\\/[^/?]+(?:[?#]|$)/.test(raw)) tracker.pollRequests += 1;
                        return tracker.originalFetch.apply(this, arguments);
                    };
                    window.__petmindAnalyzingDomStability = tracker;
                    sample();
                    return true;
                })()"""
            )
            if not installed:
                raise RuntimeError("Unable to install analyzing DOM stability observer")

        def finish_analyzing_stability_observer() -> dict[str, Any]:
            return cdp.eval_js(
                """(() => {
                    const tracker = window.__petmindAnalyzingDomStability;
                    if (!tracker) return { installed: false };
                    if (tracker.observer) tracker.observer.disconnect();
                    if (tracker.originalFetch) window.fetch = tracker.originalFetch;
                    return {
                        installed: true,
                        mounted: tracker.everMounted,
                        mounts: tracker.mounts,
                        remounts: tracker.remounts,
                        replacements: tracker.replacements,
                        observedMutations: tracker.observedMutations,
                        pollRequests: tracker.pollRequests,
                    };
                })()"""
            )

        def run_real_photo_flow(label: str, candidates: list[Path], snap_name: str) -> None:
            if not candidates:
                raise RuntimeError(f"No '{label}' photos available in dataset")
            chosen: Path | None = None
            for idx, photo_path in enumerate(candidates[:6]):
                if not cdp.eval_js("Boolean(document.querySelector('#photo'))"):
                    click_visible('[data-go="capture"]') or click_visible('[data-go="today"]')
                    wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#photo'))"), timeout=8.0, desc="#photo ready")
                cdp.upload_file("#photo", photo_path)
                q_res = wait_until(
                    lambda: cdp.eval_js(
                        """(() => {
                            if (document.querySelector(".pm-quality-loading")) return null;
                            const analyze = document.querySelector("#analyze");
                            const txt = document.body.innerText || "";
                            if (analyze) return { accepted: true, disabled: analyze.disabled };
                            if (txt.includes("重新拍摄") || txt.includes("重拍")) return { accepted: false };
                            return null;
                        })()"""
                    ),
                    timeout=25.0,
                    desc=f"quality check for {label} photo #{idx+1} ({photo_path.name})",
                )
                if q_res.get("accepted"):
                    chosen = photo_path
                    break
            if chosen is None:
                raise RuntimeError(f"All sampled '{label}' photos were rejected by quality gate")

            # Tick consent checkbox if present and unchecked, then click #analyze
            cdp.eval_js(
                """(() => {
                    const cb = document.querySelector("#consent");
                    if (cb && !cb.checked) cb.click();
                })()"""
            )
            start_analyzing_stability_observer()
            assert click_visible("#analyze"), f"Failed to click #analyze for {label} photo"
            wait_until(
                lambda: cdp.eval_js(
                    "Boolean(window.__petmindAnalyzingDomStability?.everMounted)"
                ),
                timeout=8.0,
                interval=0.1,
                desc=f"analyzing card mounted for {label}",
            )

            # Wait for real pain-v3 analysis to reach result page
            wait_until(
                lambda: cdp.eval_js("Boolean(document.querySelector('[data-page=\"result\"]'))"),
                timeout=analysis_timeout,
                interval=0.5,
                desc=f"pain-v3 result page for {label} ({chosen.name})",
            )
            stability = finish_analyzing_stability_observer()
            stability["label"] = label
            analyzing_stability.append(stability)

            # Wait for #auto-face-canvas to render the photo + 48 landmarks (non-blank!)
            canvas_check = wait_until(
                lambda: cdp.eval_js(
                    """(() => {
                        const c = document.querySelector("#auto-face-canvas");
                        if (!c || c.width === 0 || c.height === 0) return null;
                        const ctx = c.getContext("2d");
                        if (!ctx) return null;
                        const w = c.width, h = c.height;
                        const data = ctx.getImageData(0, 0, w, h).data;
                        let nonZeroAlpha = 0, minLum = 255, maxLum = 0;
                        const step = Math.max(4, Math.floor(data.length / 4000) * 4);
                        for (let i = 0; i < data.length; i += step) {
                            if (data[i + 3] > 0) {
                                nonZeroAlpha++;
                                const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
                                if (lum < minLum) minLum = lum;
                                if (lum > maxLum) maxLum = lum;
                            }
                        }
                        const statusEl = document.querySelector("#localization-image-status");
                        const txt = document.body.innerText || "";
                        const has48 = txt.includes("48 点") || txt.includes("48 个") || txt.includes("48");
                        const hasDemo = txt.includes("流程演示") || txt.includes("演示记录");
                        if (nonZeroAlpha > 20 && (maxLum - minLum) > 15) {
                            return { ok: true, w, h, nonZeroAlpha, contrast: Math.round(maxLum - minLum), has48, hasDemo, status: statusEl ? statusEl.textContent : "" };
                        }
                        return null;
                    })()"""
                ),
                timeout=20.0,
                interval=0.3,
                desc=f"non-blank #auto-face-canvas for {label}",
            )
            ok = bool(canvas_check.get("ok")) and bool(canvas_check.get("has48")) and not bool(canvas_check.get("hasDemo"))
            record(
                f"4_real_{label}_pain_v3_and_canvas",
                ok,
                f"file={chosen.name}, canvas={canvas_check['w']}x{canvas_check['h']}, contrast={canvas_check['contrast']}, has48={canvas_check['has48']}, hasDemo={canvas_check['hasDemo']}",
            )
            audit_screen(f"result_{label}")
            snap(snap_name)

        run_real_photo_flow("no_pain", photos["no_pain"], "08_result_no_pain.png")

        # Return to capture flow for the pain photo
        assert click_visible('[data-go="capture"]') or click_visible('[data-go="today"]'), "Failed to return to 观察 for pain photo"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('#photo'))"), timeout=8.0, desc="capture ready for pain photo")
        run_real_photo_flow("pain", photos["pain"], "09_result_pain.png")

        stability_ok = bool(analyzing_stability) and all(
            item.get("installed")
            and item.get("mounted")
            and item.get("mounts") == 1
            and item.get("remounts") == 0
            and item.get("replacements") == 0
            and item.get("pollRequests", 0) >= 1
            for item in analyzing_stability
        )
        stability_detail = "; ".join(
            "{label}: polls={pollRequests}, mounts={mounts}, remounts={remounts}, replacements={replacements}, mutations={observedMutations}".format(
                **item
            )
            for item in analyzing_stability
        )
        record("4c_zero_flicker_analyzing_dom_stability", stability_ok, stability_detail)

        # ===================================================================
        # FLOW 5: 记录 -> real trend points + day-grouped history across 7/30/90/全部
        # ===================================================================
        assert click_visible('[data-go="records"]'), "Failed to navigate to 记录"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('[data-page=\"records\"]'))"), timeout=8.0, desc="记录 page")

        range_summaries: list[str] = []
        all_ranges_ok = True
        for rng in ("7", "30", "90", "all"):
            assert click_visible(f'[data-range="{rng}"]'), f"Failed to click range tab {rng}"
            r_info = wait_until(
                lambda: cdp.eval_js(
                    """(() => {
                        const tc = document.querySelector("#trend-chart");
                        if (!tc || tc.querySelector(".pm-skeleton")) return null;
                        const svg = tc.querySelector("svg");
                        const empty = tc.classList.contains("pm-trend--empty");
                        const circles = svg ? svg.querySelectorAll("circle").length : 0;
                        const paths = svg ? svg.querySelectorAll("path").length : 0;
                        const days = document.querySelectorAll(".pm-history-day").length;
                        const rows = document.querySelectorAll(".pm-history-item, [data-record]").length;
                        if (svg && !empty && (circles > 0 || paths > 0) && days >= 1 && rows >= 2) {
                            return { ok: true, circles, paths, days, rows };
                        }
                        return null;
                    })()"""
                ),
                timeout=12.0,
                interval=0.25,
                desc=f"trend SVG + day-grouped records for range={rng}",
            )
            audit_screen(f"records_range_{rng}")
            if not r_info.get("ok"):
                all_ranges_ok = False
            range_summaries.append(f"{rng}:pts={r_info['circles']},days={r_info['days']},rows={r_info['rows']}")
        record("5_records_trends_and_day_history", all_ranges_ok, "; ".join(range_summaries))
        snap("10_records_trends.png")

        # ===================================================================
        # FLOW 6: 我的 -> live pain-v3 + CUDA model status, ZERO "—" dashes
        # ===================================================================
        assert click_visible('[data-go="me"]'), "Failed to navigate to 我的 for model status"
        wait_until(lambda: cdp.eval_js("Boolean(document.querySelector('[data-page=\"me\"]'))"), timeout=8.0, desc="我的 page for model status")
        model_info = cdp.eval_js(
            """(() => {
                const sec = document.querySelector('[aria-label="模型与服务状态"]') ||
                    Array.from(document.querySelectorAll("section")).find(s => (s.innerText || "").includes("模型与服务状态"));
                if (!sec) return { found: false };
                const txt = sec.innerText || "";
                const kvs = Array.from(sec.querySelectorAll(".pm-kv")).map(el => el.innerText.replace(/\\s+/g, " ").trim());
                const hasPainV3 = /pain-v3|v3/i.test(txt);
                const hasCuda = /cuda/i.test(txt);
                const hasLoaded = txt.includes("已加载");
                const hasDash = kvs.some(line => /(^|\\s)—($|\\s)/.test(line)) || txt.includes("读取中");
                return { found: true, hasPainV3, hasCuda, hasLoaded, hasDash, kvs };
            })()"""
        )
        model_ok = (
            bool(model_info.get("found"))
            and bool(model_info.get("hasPainV3"))
            and bool(model_info.get("hasCuda"))
            and bool(model_info.get("hasLoaded"))
            and not bool(model_info.get("hasDash"))
        )
        record(
            "6_me_live_pain_v3_cuda_zero_dashes",
            model_ok,
            f"painV3={model_info.get('hasPainV3')}, cuda={model_info.get('hasCuda')}, loaded={model_info.get('hasLoaded')}, dash={model_info.get('hasDash')}, kvs={model_info.get('kvs')}",
        )
        audit_screen("11_me_model_status")
        snap("11_me_model_status.png")

        # ===================================================================
        # FLOW 7: Global Red-Team Invariants
        # ===================================================================
        record("7a_zero_console_errors", len(report.console_errors) == 0, f"count={len(report.console_errors)} {report.console_errors[:3]}")
        record("7b_zero_js_exceptions", len(report.js_exceptions) == 0, f"count={len(report.js_exceptions)} {report.js_exceptions[:3]}")
        record(
            "7c_zero_failed_or_4xx_5xx_requests",
            len(report.failed_requests) == 0 and len(report.http_errors) == 0,
            f"failed={len(report.failed_requests)}, http4xx5xx={len(report.http_errors)} {(report.failed_requests + report.http_errors)[:3]}",
        )
        record("7d_zero_horizontal_overflow", len(report.overflow_events) == 0, f"overflows={len(report.overflow_events)} {report.overflow_events[:3]}")
        record("7e_zero_demo_copy", len(report.demo_copy_hits) == 0, f"demo_hits={len(report.demo_copy_hits)} {report.demo_copy_hits[:3]}")

        report.passed = all(c.passed for c in report.checks)
        return report

    except Exception as exc:
        record("fatal_unhandled_error", False, f"{type(exc).__name__}: {exc}")
        if cdp is not None:
            try:
                cdp.screenshot(vp_dir / "99_failure_state.png")
                report.screenshots.append(str(vp_dir / "99_failure_state.png"))
            except Exception:
                pass
        report.passed = False
        return report

    finally:
        if cdp is not None:
            cdp.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        shutil.rmtree(profile_dir, ignore_errors=True)


def parse_viewports(spec: str) -> list[tuple[int, int, bool]]:
    items: list[tuple[int, int, bool]] = []
    for token in spec.split(","):
        token = token.strip().lower()
        if not token:
            continue
        m = re.fullmatch(r"(\d+)x(\d+)", token)
        if not m:
            raise ValueError(f"Invalid viewport '{token}', expected WxH like 390x844")
        w, h = int(m.group(1)), int(m.group(2))
        items.append((w, h, w < 768))
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PetMind Real-Chrome CDP Commercial Acceptance Gate")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"Base URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--dataset-dir", default=DEFAULT_DATASET_DIR, help=f"COCO valid dataset dir (default: {DEFAULT_DATASET_DIR})")
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help=f"Screenshot & report output dir (default: {DEFAULT_OUT_DIR})")
    parser.add_argument("--chrome", default="", help="Explicit Chrome/Edge binary path")
    parser.add_argument("--viewports", default="390x844,1440x900", help="Comma-separated WxH viewports (default: 390x844,1440x900)")
    parser.add_argument("--analysis-timeout", type=float, default=120.0, help="Per-photo inference timeout seconds")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    chrome_bin = find_browser_binary(args.chrome)
    dataset_dir = resolve_dataset_dir(Path(args.dataset_dir))
    photos = load_labeled_cat_photos(dataset_dir)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    viewports = parse_viewports(args.viewports)

    print(f"PetMind Commercial E2E Gate")
    print(f"  base_url    : {args.base_url}")
    print(f"  chrome      : {chrome_bin}")
    print(f"  dataset_dir : {dataset_dir} (no_pain={len(photos['no_pain'])}, pain={len(photos['pain'])})")
    print(f"  out_dir     : {out_dir}")
    print(f"  viewports   : {', '.join(f'{w}x{h}' for w, h, _ in viewports)}")

    # Pre-flight check that base-url is reachable (bypassing any proxy)
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(Request(args.base_url), timeout=5.0) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status}")
    except Exception as exc:
        print(f"\n[FAIL] Cannot reach {args.base_url}: {exc}", file=sys.stderr)
        print("Start the stack first (e.g. `python scripts/run_dev.py --lan`).", file=sys.stderr)
        return 2

    solid_png = write_solid_png(out_dir / "_solid_non_cat.png")
    reports: list[ViewportReport] = []
    for w, h, mobile in viewports:
        print(f"\n--- Running Commercial Gate @ {w}x{h} (mobile={mobile}) ---", flush=True)
        rep = run_viewport_gate(
            chrome_bin=chrome_bin,
            base_url=args.base_url,
            width=w,
            height=h,
            mobile=mobile,
            photos=photos,
            solid_png=solid_png,
            out_dir=out_dir,
            analysis_timeout=args.analysis_timeout,
        )
        reports.append(rep)

    all_passed = all(r.passed for r in reports)
    summary_path = out_dir / "gate_report.json"
    summary_path.write_text(
        json.dumps(
            {
                "passed": all_passed,
                "base_url": args.base_url,
                "dataset_dir": str(dataset_dir),
                "viewports": [asdict(r) for r in reports],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n" + "=" * 64)
    print(f"  COMMERCIAL E2E GATE RESULT: {'PASS' if all_passed else 'FAIL'}")
    print(f"  Report saved to: {summary_path}")
    print("=" * 64)
    for r in reports:
        n_pass = sum(1 for c in r.checks if c.passed)
        print(f"  - {r.viewport}: {'PASS' if r.passed else 'FAIL'} ({n_pass}/{len(r.checks)} checks passed)")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
