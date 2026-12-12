#!/usr/bin/env python3
"""Launch PetMind locally, publish it through a domestic tunnel, and verify it.

The launcher deliberately keeps the application process on this computer, so
the local RTX GPU remains available.  It never stores a tunnel token in the
repository: optional clients are downloaded only under the operating system
temporary directory and tokens are passed only to the child tunnel process.

Examples (PowerShell):
  $env:NATAPP_AUTHTOKEN = "..."
  python scripts/start_public_china.py --provider natapp --authtoken $env:NATAPP_AUTHTOKEN --download-client

  $env:CPOLAR_AUTHTOKEN = "..."
  python scripts/start_public_china.py --provider cpolar --authtoken $env:CPOLAR_AUTHTOKEN --download-client

  python scripts/start_public_china.py --provider frpc --config C:\frp\frpc.toml --public-url https://petmind.example.cn
"""
from __future__ import annotations

import argparse
from collections import deque
import hashlib
import io
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from typing import Iterable
from urllib.parse import quote, urljoin, urlsplit
import zipfile

try:
    import httpx
except ImportError as exc:  # pragma: no cover - dependency is in requirements.txt
    raise SystemExit("httpx is required; install requirements.txt before running this launcher.") from exc


ROOT = Path(__file__).resolve().parents[1]
RUN_DEV = ROOT / "scripts" / "run_dev.py"
URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
CPOLAR_DOWNLOAD_PAGE = "https://www.cpolar.com/download"
NATAPP_BOOTSTRAP = "https://natapp.cn/get.ps1"
DEFAULT_WEB_PORT = 5173
DEFAULT_API_PORT = 8000


def safe_temp_dir(provider: str) -> Path:
    """Return a per-provider temp cache which can never be the repository."""
    directory = (Path(tempfile.gettempdir()) / "petmind-china-tunnel" / provider).resolve()
    if directory == ROOT or ROOT in directory.parents:
        raise RuntimeError("Refusing to place tunnel clients inside the repository")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def direct_client(timeout: float = 15.0) -> httpx.Client:
    """A client which ignores HTTP(S)_PROXY/ALL_PROXY by construction."""
    return httpx.Client(
        trust_env=False,
        follow_redirects=True,
        timeout=httpx.Timeout(connect=timeout, read=timeout, write=timeout, pool=timeout),
        headers={"User-Agent": "PetMind-China-Public-Launcher/1.0"},
    )


def redact(value: str, secret: str | None) -> str:
    return value.replace(secret, "<redacted>") if secret else value


def executable_name(provider: str) -> str:
    names = {"natapp": "natapp", "cpolar": "cpolar", "frpc": "frpc"}
    name = names[provider]
    return f"{name}.exe" if os.name == "nt" else name


def find_client(provider: str, explicit: str | None) -> Path | None:
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Tunnel client does not exist: {candidate}")
        return candidate
    cached = safe_temp_dir(provider) / executable_name(provider)
    if cached.is_file():
        return cached
    found = shutil.which(executable_name(provider)) or shutil.which(executable_name(provider).removesuffix(".exe"))
    return Path(found).resolve() if found else None


def _platform_tokens() -> tuple[str, str]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system.startswith("win"):
        os_token = "windows"
    elif system == "darwin":
        os_token = "darwin"
    elif system == "linux":
        os_token = "linux"
    else:
        raise RuntimeError(f"Automatic client download is unsupported on {platform.system()}")
    arch_token = "arm64" if machine in {"arm64", "aarch64"} else "amd64"
    return os_token, arch_token


def _official_cpolar_asset(client: httpx.Client) -> str:
    """Discover the currently linked official archive instead of pinning a stale URL."""
    os_token, arch_token = _platform_tokens()
    page = client.get(CPOLAR_DOWNLOAD_PAGE)
    page.raise_for_status()
    links = re.findall(r"(?:href|src)\s*=\s*[\"']([^\"']+)", page.text, flags=re.IGNORECASE)
    candidates: list[str] = []
    for link in links:
        url = urljoin(CPOLAR_DOWNLOAD_PAGE, link.replace("&#038;", "&"))
        lowered = url.lower()
        if "cpolar" not in lowered or not lowered.endswith((".zip", ".tar.gz", ".tgz")):
            continue
        if os_token not in lowered:
            continue
        if arch_token not in lowered and not (arch_token == "amd64" and "x86_64" in lowered):
            continue
        candidates.append(url)
    if not candidates:
        raise RuntimeError(
            f"Could not find a {os_token}/{arch_token} cpolar archive on {CPOLAR_DOWNLOAD_PAGE}. "
            "Download it manually from that official page and pass --client <path>."
        )
    # Prefer the native client archive rather than any demo/package asset.
    candidates.sort(key=lambda value: ("setup" not in value.lower(), len(value)), reverse=True)
    return candidates[0]


def _extract_client(archive: bytes, source_url: str, provider: str, destination: Path) -> Path:
    expected = executable_name(provider).lower()
    files: list[tuple[str, bytes]] = []
    msi_payload: bytes | None = None
    if source_url.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            for name in bundle.namelist():
                if Path(name).name.lower() == expected:
                    files.append((name, bundle.read(name)))
                elif provider == "cpolar" and os.name == "nt" and Path(name).suffix.lower() == ".msi":
                    # cpolar's current official Windows archive contains an
                    # MSI. Extract it administratively into TEMP rather than
                    # performing a machine-wide install.
                    msi_payload = bundle.read(name)
    elif source_url.lower().endswith((".tar.gz", ".tgz")):
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
            for item in bundle.getmembers():
                if item.isfile() and Path(item.name).name.lower() == expected:
                    extracted = bundle.extractfile(item)
                    if extracted:
                        files.append((item.name, extracted.read()))
    else:
        files.append((expected, archive))
    target = destination / executable_name(provider)
    if not files and msi_payload is not None:
        installer = destination / "cpolar-official.msi"
        staging = destination / "cpolar-msi-extract"
        installer.write_bytes(msi_payload)
        completed = subprocess.run(
            ["msiexec.exe", "/a", str(installer), "/qn", f"TARGETDIR={staging}"],
            text=True,
            capture_output=True,
            check=False,
        )
        extracted = next((path for path in staging.rglob(expected) if path.is_file()), None)
        if completed.returncode != 0 or extracted is None:
            detail = (completed.stderr or completed.stdout or "MSI extraction did not yield cpolar.exe").strip()
            raise RuntimeError(f"Official cpolar MSI extraction failed: {detail}")
        target.write_bytes(extracted.read_bytes())
        return target
    if not files:
        raise RuntimeError(f"Official archive {source_url} did not contain {expected}")
    target.write_bytes(files[0][1])
    if os.name != "nt":
        target.chmod(target.stat().st_mode | 0o111)
    return target


def download_cpolar(cache: Path) -> Path:
    with direct_client(timeout=45.0) as client:
        source_url = _official_cpolar_asset(client)
        response = client.get(source_url)
        response.raise_for_status()
    digest = hashlib.sha256(response.content).hexdigest()
    target = _extract_client(response.content, source_url, "cpolar", cache)
    print(f"Downloaded official cpolar client to {target} (sha256={digest})", flush=True)
    return target


def download_natapp(cache: Path, authtoken: str) -> Path:
    """Use NATAPP's documented Windows bootstrap in the explicit TEMP cache.

    NATAPP currently issues the Windows binary through its authenticated
    official bootstrap rather than a stable, unauthenticated archive URL.  It
    is run only when the caller explicitly requests --download-client.
    """
    if os.name != "nt":
        raise RuntimeError(
            "Automatic NATAPP download is implemented for Windows only. Download from https://natapp.cn/download "
            "and pass --client on this platform."
        )
    env = dict(os.environ)
    env["PETMIND_TUNNEL_CACHE"] = str(cache)
    env["PETMIND_NATAPP_AUTHTOKEN"] = authtoken
    ps = (
        "$ErrorActionPreference='Stop'; "
        "Set-Location -LiteralPath $env:PETMIND_TUNNEL_CACHE; "
        "$u='https://natapp.cn/get.ps1?authtoken=' + [uri]::EscapeDataString($env:PETMIND_NATAPP_AUTHTOKEN); "
        "& ([scriptblock]::Create((Invoke-RestMethod -UseBasicParsing -Uri $u)))"
    )
    completed = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps],
        cwd=cache,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    target = next((path for path in cache.rglob("natapp.exe") if path.is_file()), None)
    if completed.returncode != 0 or target is None:
        detail = redact((completed.stderr or completed.stdout or "official bootstrap failed").strip(), authtoken)
        raise RuntimeError(f"NATAPP official download failed: {detail}")
    canonical = cache / "natapp.exe"
    if target.resolve() != canonical.resolve():
        canonical.write_bytes(target.read_bytes())
        target = canonical
    print(f"Downloaded official NATAPP client to {target}", flush=True)
    return target


def ensure_client(args: argparse.Namespace) -> Path:
    client = find_client(args.provider, args.client)
    if client:
        return client
    if not args.download_client:
        raise RuntimeError(
            f"{args.provider} client was not found. Install it or re-run with --download-client "
            "to place the official client under the OS temporary directory."
        )
    cache = safe_temp_dir(args.provider)
    if args.provider == "cpolar":
        return download_cpolar(cache)
    if args.provider == "natapp":
        if not args.authtoken:
            raise RuntimeError("--authtoken is required for NATAPP's official download")
        return download_natapp(cache, args.authtoken)
    raise RuntimeError("frpc is intentionally not downloaded automatically; use the official frp release and pass --client.")


class TunnelOutput:
    """Forward tunnel output while retaining enough lines to discover its URL."""

    def __init__(self, process: subprocess.Popen[str], secret: str | None):
        self.process = process
        self.secret = secret
        self.lines: deque[str] = deque(maxlen=400)
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        if self.process.stdout is None:
            return
        for raw in self.process.stdout:
            line = raw.rstrip()
            self.lines.append(line)
            print(f"[tunnel] {redact(line, self.secret)}", flush=True)

    def urls(self) -> Iterable[str]:
        seen: set[str] = set()
        for line in tuple(self.lines):
            for raw in URL_RE.findall(line):
                candidate = raw.rstrip(".,;:)]}，。")
                parsed = urlsplit(candidate)
                if not parsed.hostname or parsed.hostname in {"127.0.0.1", "localhost", "0.0.0.0"}:
                    continue
                if candidate not in seen:
                    seen.add(candidate)
                    yield candidate


def wait_for_local_stack(web_port: int, timeout: float = 60.0) -> None:
    url = f"http://127.0.0.1:{web_port}/api/v1/capabilities"
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    with direct_client(timeout=3.0) as client:
        while time.monotonic() < deadline:
            try:
                response = client.get(url)
                if response.status_code == 200:
                    print(f"PetMind local stack ready: {url}", flush=True)
                    return
                last_error = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.4)
    raise RuntimeError(f"PetMind local stack did not become ready within {timeout:.0f}s: {last_error}")


def verify_public_url(public_url: str) -> tuple[int, float, str]:
    parsed = urlsplit(public_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("--public-url must be an absolute http(s) URL")
    target = public_url.rstrip("/") + "/api/v1/capabilities"
    started = time.monotonic()
    # This is intentionally trust_env=False: verification must not follow
    # HTTP_PROXY/HTTPS_PROXY/ALL_PROXY into Clash or another local proxy.
    with direct_client(timeout=20.0) as client:
        response = client.get(target)
    elapsed = (time.monotonic() - started) * 1000
    if response.status_code != 200:
        raise RuntimeError(f"GET {target} returned HTTP {response.status_code}")
    try:
        payload = response.json()
        provider = str(payload.get("provider") or payload.get("analysis_provider") or "unknown")
    except ValueError:
        provider = "non-JSON response"
    return response.status_code, elapsed, provider


def start_local_dev(args: argparse.Namespace) -> subprocess.Popen[str]:
    command = [
        sys.executable,
        str(RUN_DEV),
        "--lan",
        "--web-port",
        str(args.web_port),
        "--api-port",
        str(args.api_port),
    ]
    print(f"Starting PetMind local stack on 0.0.0.0:{args.web_port} …", flush=True)
    return subprocess.Popen(command, cwd=ROOT, text=True)


def tunnel_command(args: argparse.Namespace, client: Path) -> list[str]:
    if args.provider == "natapp":
        if not args.authtoken:
            raise RuntimeError("NATAPP requires --authtoken from its tunnel dashboard")
        return [str(client), f"-authtoken={args.authtoken}", "-log=stdout", *args.tunnel_arg]
    if args.provider == "cpolar":
        if not args.authtoken:
            raise RuntimeError("cpolar requires --authtoken from https://dashboard.cpolar.com/auth")
        auth = subprocess.run(
            [str(client), "authtoken", args.authtoken],
            cwd=client.parent,
            env=tunnel_environment("cpolar"),
            text=True,
            capture_output=True,
            check=False,
        )
        if auth.returncode != 0:
            detail = redact((auth.stderr or auth.stdout or "cpolar authtoken failed").strip(), args.authtoken)
            raise RuntimeError(detail)
        return [str(client), "http", str(args.web_port), "-region=cn_top", "-log=stdout", *args.tunnel_arg]
    if not args.config:
        raise RuntimeError("frpc requires --config <frpc.toml-or-ini>")
    config = Path(args.config).expanduser().resolve()
    if not config.is_file():
        raise FileNotFoundError(f"frpc config does not exist: {config}")
    return [str(client), "-c", str(config), *args.tunnel_arg]


def tunnel_environment(provider: str) -> dict[str, str]:
    """Keep cpolar's direct China tunnel traffic out of any local VPN proxy."""
    environment = dict(os.environ)
    if provider == "cpolar":
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            environment.pop(name, None)
    return environment


def stop_process(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start local PetMind and publish one verified China-accessible public URL."
    )
    parser.add_argument("--provider", choices=("natapp", "cpolar", "frpc"), required=True)
    parser.add_argument("--authtoken", help="NATAPP/cpolar token; never written to the repository or echoed")
    parser.add_argument("--config", help="Required frpc TOML/INI config path")
    parser.add_argument("--client", help="Existing tunnel executable path")
    parser.add_argument("--download-client", action="store_true", help="Download an official NATAPP/cpolar client to the OS TEMP directory")
    parser.add_argument("--public-url", help="Known public URL; required for frpc when it cannot print one")
    parser.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT)
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--tunnel-arg", action="append", default=[], help="Extra argument passed through to the tunnel client (repeatable)")
    args = parser.parse_args(argv)
    if not all(1024 <= port <= 65535 for port in (args.web_port, args.api_port)) or args.web_port == args.api_port:
        parser.error("--web-port and --api-port must be distinct ports from 1024 through 65535")
    if args.provider == "frpc" and not args.public_url:
        parser.error("--provider frpc needs --public-url so the launcher can verify the mapped HTTPS/HTTP endpoint")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    local_process: subprocess.Popen[str] | None = None
    tunnel_process: subprocess.Popen[str] | None = None
    try:
        client = ensure_client(args)
        local_process = start_local_dev(args)
        wait_for_local_stack(args.web_port)

        command = tunnel_command(args, client)
        printable = " ".join(redact(part, args.authtoken) for part in command)
        print(f"Starting {args.provider} tunnel: {printable}", flush=True)
        tunnel_process = subprocess.Popen(
            command,
            cwd=client.parent,
            env=tunnel_environment(args.provider),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        output = TunnelOutput(tunnel_process, args.authtoken)

        candidates: list[str] = [args.public_url] if args.public_url else []
        attempted: set[str] = set()
        deadline = time.monotonic() + 75.0
        last_error = "waiting for a public URL in tunnel output"
        while time.monotonic() < deadline:
            if tunnel_process.poll() is not None:
                raise RuntimeError(f"{args.provider} exited before a verified public URL was available (exit {tunnel_process.returncode})")
            candidates.extend(url for url in output.urls() if url not in candidates)
            for public_url in candidates:
                if public_url in attempted:
                    continue
                attempted.add(public_url)
                try:
                    status, latency_ms, provider = verify_public_url(public_url)
                except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                    last_error = str(exc)
                    continue
                print("\n" + "=" * 72)
                print(f"Public URL (China direct): {public_url}")
                print(f"Verified without proxy: GET {public_url.rstrip('/')}/api/v1/capabilities -> HTTP {status} in {latency_ms:.0f} ms (provider={provider})")
                print("Keep this terminal open while sharing the URL; Ctrl+C stops both tunnel and PetMind.")
                print("=" * 72, flush=True)
                while tunnel_process.poll() is None and local_process.poll() is None:
                    time.sleep(0.5)
                if local_process.poll() is not None:
                    raise RuntimeError("PetMind local stack exited; tunnel has been stopped")
                raise RuntimeError(f"{args.provider} tunnel exited (exit {tunnel_process.returncode})")
            time.sleep(0.35)
        raise RuntimeError(f"Timed out waiting for a verified public URL: {last_error}")
    except KeyboardInterrupt:
        print("Stopping public PetMind session …", flush=True)
        return 0
    except Exception as exc:
        print(f"[ERROR] {redact(str(exc), args.authtoken)}", file=sys.stderr)
        return 1
    finally:
        stop_process(tunnel_process)
        stop_process(local_process)


if __name__ == "__main__":
    raise SystemExit(main())
