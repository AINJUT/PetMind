#!/usr/bin/env python3
"""China-direct LAN Wi-Fi access helper for PetMind (stdlib only).

Detects real LAN IPv4 addresses (excluding Clash/Mihomo 198.18.0.0/15 TUN,
loopback, APIPA 169.254.*, and virtual/VPN adapters), checks Windows Defender
Firewall inbound status for the target port, verifies local & LAN HTTP/API
reachability bypassing any system proxy, and prints a scannable Unicode QR code
so the phone camera can open PetMind directly over same Wi-Fi with zero VPN.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
import ipaddress
import json
import os
import platform
import re
import socket
import subprocess
import sys
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

# Interface name / description fragments that indicate virtual, VPN, or tunnel adapters.
VIRTUAL_ADAPTER_KEYWORDS = (
    "meta",
    "clash",
    "mihomo",
    "sing-box",
    "wintun",
    "utun",
    "tailscale",
    "zerotier",
    "sangfor",
    "atrust",
    "vpn",
    "wireguard",
    "vethernet",
    "hyper-v",
    "wsl",
    "docker",
    "vmware",
    "virtualbox",
    "vbox",
    "bluetooth",
    "蓝牙",
    "loopback",
    "npcap",
    "hamachi",
    "radmin",
    "teredo",
    "isatap",
    "tunnel",
    "tap-windows",
    "openvpn",
)

WIFI_KEYWORDS = ("wi-fi", "wifi", "wlan", "wireless", "无线", "802.11")


@dataclass
class LanCandidate:
    ip: str
    interface: str
    description: str = ""
    network_category: str = ""
    is_wifi: bool = False
    is_private: bool = True


@dataclass
class FilteredAdapter:
    ip: str
    interface: str
    reason: str


@dataclass
class FirewallStatus:
    supported: bool
    profiles_enabled: dict[str, bool]
    active_categories: list[str]
    port_allowed: bool | None
    matching_rules: list[str]
    blocked_profiles: list[str]
    fix_command: str
    remove_command: str
    note: str = ""


@dataclass
class ProbeResult:
    url: str
    ok: bool
    status: int | None = None
    error: str = ""
    detail: dict | None = None


# ---------------------------------------------------------------------------
# Pure-Python ISO/IEC 18004 QR Code Encoder (Byte Mode, ECC Level L, V1..V6)
# ---------------------------------------------------------------------------

# Version specs for Error Correction Level L (single block for V1-V5, 2 blocks for V6)
# (version, size, total_data_cw, ecc_per_block, num_blocks, alignment_centers)
_QR_VERSION_SPECS = [
    (1, 21, 19, 7, 1, []),
    (2, 25, 34, 10, 1, [6, 18]),
    (3, 29, 55, 15, 1, [6, 22]),
    (4, 33, 80, 20, 1, [6, 26]),
    (5, 37, 108, 26, 1, [6, 30]),
    (6, 41, 136, 18, 2, [6, 34]),
]

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _GF_EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, a in enumerate(poly):
            for k, b in enumerate(factor):
                nxt[j + k] ^= _gf_mul(a, b)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_generator(ecc_len)
    rem = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j, g in enumerate(gen):
                rem[i + j] ^= _gf_mul(g, coef)
    return rem[len(data) :]


def _format_bits(ecc_bits: int, mask_id: int) -> int:
    """Compute 15-bit BCH format info for (ecc_bits, mask_id). Level L = 0b01."""
    data = (ecc_bits << 3) | mask_id
    rem = data << 10
    gen = 0b10100110111
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= gen << (shift - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _qr_mask_fn(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _qr_penalty(grid: list[list[bool]]) -> int:
    size = len(grid)
    score = 0
    # Rule 1: runs of 5+ same color in rows and columns
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Rule 3: finder-like pattern 1011101 with 4 light modules on either side
    pat_a = [True, False, True, True, True, False, True, False, False, False, False]
    pat_b = [False, False, False, False, True, False, True, True, True, False, True]
    for r in range(size):
        row = grid[r]
        for c in range(size - 10):
            seg = row[c : c + 11]
            if seg == pat_a or seg == pat_b:
                score += 40
    for c in range(size):
        col = [grid[r][c] for r in range(size)]
        for r in range(size - 10):
            seg = col[r : r + 11]
            if seg == pat_a or seg == pat_b:
                score += 40
    # Rule 4: dark module balance
    dark = sum(1 for row in grid for cell in row if cell)
    pct = (dark * 100) // (size * size)
    score += (abs(pct - 50) // 5) * 10
    return score


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode UTF-8 text into a QR matrix (True=dark, False=light), ECC Level L."""
    payload = text.encode("utf-8")
    spec = None
    for candidate in _QR_VERSION_SPECS:
        # 4-bit mode + 8-bit length + payload bytes <= total_data_cw * 8
        if len(payload) <= candidate[2] - 2:
            spec = candidate
            break
    if spec is None:
        raise ValueError(f"URL too long for built-in QR encoder ({len(payload)} bytes > 134)")

    version, size, total_data_cw, ecc_per_block, num_blocks, align_centers = spec

    # Build bit stream: Byte mode (0100) + 8-bit char count + data + terminator + pad
    bits: list[int] = []

    def append_bits(value: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((value >> shift) & 1)

    append_bits(0b0100, 4)
    append_bits(len(payload), 8)
    for byte in payload:
        append_bits(byte, 8)
    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    append_bits(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw = [0] * (len(bits) // 8)
    for i in range(len(data_cw)):
        val = 0
        for b in bits[i * 8 : (i + 1) * 8]:
            val = (val << 1) | b
        data_cw[i] = val

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pad_idx])
        pad_idx ^= 1

    # Split into blocks and interleave data + ECC codewords
    block_size = total_data_cw // num_blocks
    data_blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    for b in range(num_blocks):
        chunk = data_cw[b * block_size : (b + 1) * block_size]
        data_blocks.append(chunk)
        ecc_blocks.append(_rs_remainder(chunk, ecc_per_block))

    codewords: list[int] = []
    for i in range(block_size):
        for blk in data_blocks:
            codewords.append(blk[i])
    for i in range(ecc_per_block):
        for blk in ecc_blocks:
            codewords.append(blk[i])

    # Place function patterns on base grid
    base: list[list[bool]] = [[False] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            base[r][c] = val
            reserved[r][c] = True

    # Finder patterns + separators
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, in_outer and (on_border or in_center))

    # Timing patterns
    for i in range(8, size - 8):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # Alignment patterns
    for ar in align_centers:
        for ac in align_centers:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = max(abs(dr), abs(dc)) != 1
                    set_func(ar + dr, ac + dc, val)

    # Dark module (4*version + 9, 8)
    set_func(4 * version + 9, 8, True)

    # Reserve format info strips
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place data bits in zig-zag columns
    all_bits: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            all_bits.append((cw >> shift) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    val = bool(all_bits[bit_idx]) if bit_idx < len(all_bits) else False
                    base[row][c] = val
                    bit_idx += 1
        col -= 2
        upward = not upward

    def apply_format(grid: list[list[bool]], mask_id: int) -> None:
        fmt = _format_bits(0b01, mask_id)  # Level L = 01
        # Bit 14 (MSB) to bit 0 (LSB)
        bits_fmt = [(fmt >> i) & 1 for i in range(14, -1, -1)]
        # Top-left around finder
        coords_a = [
            (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
            (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
        ]
        # Bottom-left + top-right
        coords_b = [
            (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
            (size - 5, 8), (size - 6, 8), (size - 7, 8),
            (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
            (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
        ]
        for (r, c), bit in zip(coords_a, bits_fmt):
            grid[r][c] = bool(bit)
        for (r, c), bit in zip(coords_b, bits_fmt):
            grid[r][c] = bool(bit)

    best_grid = None
    best_penalty = 10**9
    for mask_id in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _qr_mask_fn(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        apply_format(cand, mask_id)
        pen = _qr_penalty(cand)
        if pen < best_penalty:
            best_penalty = pen
            best_grid = cand

    assert best_grid is not None
    return best_grid


def render_qr_terminal(text: str, *, quiet_zone: int = 2, ascii_only: bool = False) -> str:
    """Render QR code using compact Unicode half-blocks (white background, dark modules)."""
    matrix = encode_qr_matrix(text)
    size = len(matrix)
    padded_w = size + quiet_zone * 2
    padded = [[False] * padded_w for _ in range(quiet_zone)]
    for row in matrix:
        padded.append([False] * quiet_zone + row + [False] * quiet_zone)
    padded.extend([[False] * padded_w for _ in range(quiet_zone)])

    if ascii_only:
        return "\n".join("".join("  " if cell else "##" for cell in row) for row in padded)

    # On dark terminals, drawing light modules as solid light blocks (█) and dark modules
    # as spaces creates crisp white quiet-zone + dark foreground patterns phone cameras love.
    lines: list[str] = []
    for r in range(0, len(padded), 2):
        top = padded[r]
        bot = padded[r + 1] if r + 1 < len(padded) else [False] * padded_w
        chars: list[str] = []
        for t, b in zip(top, bot):
            # t/b True = dark QR module, False = light QR background
            if not t and not b:
                chars.append("█")
            elif not t and b:
                chars.append("▀")
            elif t and not b:
                chars.append("▄")
            else:
                chars.append(" ")
        lines.append("".join(chars))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LAN IPv4 Detection (Windows PowerShell + Cross-Platform Fallback)
# ---------------------------------------------------------------------------


def classify_ipv4(ip_str: str, iface_name: str = "", iface_desc: str = "") -> tuple[bool, str]:
    """Return (is_real_lan, exclusion_reason)."""
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ipaddress.AddressValueError:
        return False, "invalid IPv4"

    if addr.is_loopback:
        return False, "loopback (127.0.0.0/8)"
    if addr.is_link_local:
        return False, "link-local/APIPA (169.254.0.0/16)"
    if addr in ipaddress.IPv4Network("198.18.0.0/15"):
        return False, "Clash/Mihomo TUN or benchmark range (198.18.0.0/15)"
    if addr.is_multicast or addr.is_unspecified or addr.is_reserved:
        return False, "reserved/non-unicast"

    haystack = f"{iface_name} {iface_desc}".lower()
    for kw in VIRTUAL_ADAPTER_KEYWORDS:
        if kw in haystack:
            return False, f"virtual/VPN adapter ({kw})"

    if addr in ipaddress.IPv4Network("100.64.0.0/10"):
        return False, "CGNAT/mesh overlay (100.64.0.0/10)"

    if not addr.is_private:
        return False, "non-RFC1918 public address"

    return True, ""


def _run_powershell_json(script: str, timeout: float = 12.0) -> list[dict]:
    wrapped = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f"$res = @({script}); "
        "if ($res.Count -eq 0) { '[]' } else { $res | ConvertTo-Json -Depth 4 -Compress }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", wrapped],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        return []
    raw = proc.stdout.strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    if isinstance(parsed, dict):
        return [parsed]
    return parsed if isinstance(parsed, list) else []


def detect_lan_ipv4_addresses() -> tuple[list[LanCandidate], list[FilteredAdapter]]:
    """Detect real LAN IPv4 addresses and report filtered virtual/proxy adapters."""
    candidates: list[LanCandidate] = []
    filtered: list[FilteredAdapter] = []
    seen_ips: set[str] = set()

    if platform.system() == "Windows":
        ps_script = (
            "$adapters = @{}; Get-NetAdapter -ErrorAction SilentlyContinue | ForEach-Object { $adapters[$_.InterfaceIndex] = $_ }; "
            "$profiles = @{}; Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object { $profiles[$_.InterfaceIndex] = $_.NetworkCategory.ToString() }; "
            "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object { "
            "  $a = $adapters[$_.InterfaceIndex]; "
            "  [PSCustomObject]@{ "
            "    IPAddress = $_.IPAddress; "
            "    InterfaceAlias = $_.InterfaceAlias; "
            "    AddressState = $_.AddressState.ToString(); "
            "    Status = if ($a) { $a.Status.ToString() } else { '' }; "
            "    Description = if ($a) { $a.InterfaceDescription } else { '' }; "
            "    NetworkCategory = if ($profiles.ContainsKey($_.InterfaceIndex)) { $profiles[$_.InterfaceIndex] } else { '' } "
            "  } "
            "}"
        )
        rows = []
        try:
            rows = _run_powershell_json(ps_script)
        except Exception:
            rows = []

        for row in rows:
            ip = str(row.get("IPAddress") or "").strip()
            if not ip or ip in seen_ips:
                continue
            seen_ips.add(ip)
            iface = str(row.get("InterfaceAlias") or "")
            desc = str(row.get("Description") or "")
            status = str(row.get("Status") or "")
            net_cat = str(row.get("NetworkCategory") or "")
            if status and status.lower() not in ("up",):
                filtered.append(FilteredAdapter(ip=ip, interface=iface, reason=f"adapter {status}"))
                continue
            ok, reason = classify_ipv4(ip, iface, desc)
            if not ok:
                filtered.append(FilteredAdapter(ip=ip, interface=iface, reason=reason))
                continue
            hay = f"{iface} {desc}".lower()
            is_wifi = any(kw in hay for kw in WIFI_KEYWORDS)
            candidates.append(
                LanCandidate(
                    ip=ip,
                    interface=iface,
                    description=desc,
                    network_category=net_cat,
                    is_wifi=is_wifi,
                    is_private=True,
                )
            )

    # Cross-platform fallback if PowerShell wasn't available or returned nothing
    if not candidates:
        fallback_ips: list[str] = []
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in fallback_ips:
                    fallback_ips.append(ip)
        except OSError:
            pass
        # Probe default outbound socket (without actually sending packets)
        for target in ("192.168.1.1", "10.0.0.1", "223.5.5.5"):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect((target, 80))
                ip = s.getsockname()[0]
                s.close()
                if ip not in fallback_ips:
                    fallback_ips.insert(0, ip)
            except OSError:
                pass
        for ip in fallback_ips:
            if ip in seen_ips:
                continue
            seen_ips.add(ip)
            ok, reason = classify_ipv4(ip)
            if ok:
                candidates.append(LanCandidate(ip=ip, interface="default"))
            else:
                filtered.append(FilteredAdapter(ip=ip, interface="default", reason=reason))

    # Sort: Wi-Fi first, then 192.168.*, then 10.*, then 172.16-31.*
    def sort_key(item: LanCandidate) -> tuple[int, int, str]:
        prefix_rank = 0 if item.ip.startswith("192.168.") else 1 if item.ip.startswith("10.") else 2
        return (0 if item.is_wifi else 1, prefix_rank, item.ip)

    candidates.sort(key=sort_key)
    return candidates, filtered


# ---------------------------------------------------------------------------
# Windows Defender Firewall Inspection (works without Administrator elevation)
# ---------------------------------------------------------------------------


def _port_in_spec(port: int, spec: str) -> bool:
    spec = spec.strip().lower()
    if not spec or spec == "any":
        return False  # Do not count blanket program rules as explicit TCP port allows
    for token in spec.split(","):
        token = token.strip()
        if "-" in token:
            parts = token.split("-", 1)
            if parts[0].isdigit() and parts[1].isdigit():
                if int(parts[0]) <= port <= int(parts[1]):
                    return True
        elif token.isdigit() and int(token) == port:
            return True
    return False


def _parse_netsh_profiles(text: str) -> dict[str, bool]:
    profiles: dict[str, bool] = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"^(Domain|Private|Public)\s+Profile", line.strip(), re.I)
        if m:
            current = m.group(1).capitalize()
            continue
        if current and re.match(r"^State\s+", line.strip(), re.I):
            profiles[current] = "ON" in line.upper()
    return profiles


def _parse_netsh_inbound_port_rules(text: str, port: int) -> list[dict[str, str]]:
    """Parse netsh advfirewall inbound rules and return enabled Allow TCP rules matching port."""
    matched: list[dict[str, str]] = []
    block: dict[str, str] = {}

    def flush() -> None:
        if not block:
            return
        enabled = block.get("enabled", "").lower() in ("yes", "是", "true")
        action = block.get("action", "").lower() in ("allow", "允许")
        proto = block.get("protocol", "").lower()
        local_port = block.get("localport", "")
        if enabled and action and proto in ("tcp", "any") and _port_in_spec(port, local_port):
            matched.append(dict(block))

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("---"):
            continue
        if re.match(r"^(Rule Name|规则名称)\s*:", line, re.I):
            flush()
            block = {"name": line.split(":", 1)[1].strip()}
            continue
        if ":" in line and block:
            key, val = line.split(":", 1)
            norm = key.strip().lower()
            if norm in ("enabled", "已启用"):
                block["enabled"] = val.strip()
            elif norm in ("direction", "方向"):
                block["direction"] = val.strip()
            elif norm in ("profiles", "配置文件"):
                block["profiles"] = val.strip()
            elif norm in ("protocol", "协议"):
                block["protocol"] = val.strip()
            elif norm in ("localport", "本地端口"):
                block["localport"] = val.strip()
            elif norm in ("action", "操作"):
                block["action"] = val.strip()
    flush()
    return matched


def check_windows_firewall(port: int, active_categories: Iterable[str]) -> FirewallStatus:
    rule_name = f"PetMind LAN Web (TCP {port})"
    fix_cmd = (
        f'New-NetFirewallRule -DisplayName "{rule_name}" '
        f"-Direction Inbound -Protocol TCP -LocalPort {port} -Action Allow -Profile Private,Public"
    )
    remove_cmd = f'Remove-NetFirewallRule -DisplayName "{rule_name}"'

    if platform.system() != "Windows":
        return FirewallStatus(
            supported=False,
            profiles_enabled={},
            active_categories=list(active_categories),
            port_allowed=None,
            matching_rules=[],
            blocked_profiles=[],
            fix_command="",
            remove_command="",
            note="Non-Windows host; ensure local firewall permits inbound TCP on this port.",
        )

    profiles_enabled: dict[str, bool] = {}
    matching_rules: list[str] = []
    allowed_profiles: set[str] = set()

    try:
        p_state = subprocess.run(
            ["netsh", "advfirewall", "show", "allprofiles", "state"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=6,
        )
        if p_state.returncode == 0:
            profiles_enabled = _parse_netsh_profiles(p_state.stdout)

        p_rules = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=all", "dir=in"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        )
        if p_rules.returncode == 0:
            rules = _parse_netsh_inbound_port_rules(p_rules.stdout, port)
            for rule in rules:
                matching_rules.append(f"{rule.get('name', 'unnamed')} ({rule.get('profiles', 'Any')})")
                prof_text = rule.get("profiles", "").lower()
                if "any" in prof_text or "任何" in prof_text:
                    allowed_profiles.update({"Domain", "Private", "Public"})
                else:
                    if "domain" in prof_text or "域" in prof_text:
                        allowed_profiles.add("Domain")
                    if "private" in prof_text or "专用" in prof_text:
                        allowed_profiles.add("Private")
                    if "public" in prof_text or "公用" in prof_text:
                        allowed_profiles.add("Public")
    except Exception as exc:
        return FirewallStatus(
            supported=True,
            profiles_enabled=profiles_enabled,
            active_categories=sorted(set(c for c in active_categories if c)),
            port_allowed=None,
            matching_rules=[],
            blocked_profiles=[],
            fix_command=fix_cmd,
            remove_command=remove_cmd,
            note=f"Firewall inspection error: {exc}",
        )

    cats = sorted(set(c for c in active_categories if c))
    target_profiles = cats if cats else ["Private", "Public"]
    blocked_profiles = [
        p for p in target_profiles if profiles_enabled.get(p, True) and p not in allowed_profiles
    ]
    any_fw_on = any(profiles_enabled.get(p, True) for p in target_profiles)
    port_allowed = (not any_fw_on) or (len(blocked_profiles) == 0)

    note = ""
    if not port_allowed:
        cat_hint = ", ".join(blocked_profiles)
        note = (
            f"Windows Defender Firewall is ON for {cat_hint} with no inbound Allow rule "
            f"for TCP {port}. Phones on the same Wi-Fi will time out until allowed."
        )
    else:
        note = f"Inbound TCP {port} is permitted on active profile(s): {', '.join(target_profiles)}."

    return FirewallStatus(
        supported=True,
        profiles_enabled=profiles_enabled,
        active_categories=cats,
        port_allowed=port_allowed,
        matching_rules=matching_rules,
        blocked_profiles=blocked_profiles,
        fix_command=fix_cmd,
        remove_command=remove_cmd,
        note=note,
    )


# ---------------------------------------------------------------------------
# Direct (Proxy-Bypassed) HTTP Reachability Probes
# ---------------------------------------------------------------------------


def probe_http(url: str, *, timeout: float = 2.5, parse_json: bool = False) -> ProbeResult:
    opener = build_opener(ProxyHandler({}))  # Bypass HTTP_PROXY / HTTPS_PROXY / Clash proxy
    req = Request(url, headers={"User-Agent": "PetMind-LAN-Helper/1.0"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            detail = None
            if parse_json:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    detail = json.loads(raw)
                except json.JSONDecodeError:
                    detail = None
            return ProbeResult(url=url, ok=(200 <= status < 400), status=status, detail=detail)
    except HTTPError as exc:
        return ProbeResult(url=url, ok=False, status=exc.code, error=f"HTTP {exc.code} {exc.reason}")
    except URLError as exc:
        return ProbeResult(url=url, ok=False, error=str(exc.reason))
    except Exception as exc:
        return ProbeResult(url=url, ok=False, error=f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def _supports_unicode_stdout() -> bool:
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    return "utf" in enc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PetMind China-direct LAN Wi-Fi access checker & QR code helper"
    )
    parser.add_argument("--port", type=int, default=5173, help="PetMind web port (default: 5173)")
    parser.add_argument("--api-port", type=int, default=8000, help="Direct backend API port (default: 8000)")
    parser.add_argument("--host", default="", help="Override detected LAN IPv4 address")
    parser.add_argument("--timeout", type=float, default=1.5, help="HTTP probe timeout in seconds")
    parser.add_argument("--no-qr", action="store_true", help="Do not print QR code")
    parser.add_argument("--ascii", action="store_true", help="Use ASCII characters for QR code")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON summary")
    args = parser.parse_args(argv)

    if not (1 <= args.port <= 65535):
        parser.error("--port must be between 1 and 65535")

    candidates, filtered = detect_lan_ipv4_addresses()
    if args.host:
        primary = LanCandidate(ip=args.host, interface="manual")
        candidates = [primary] + [c for c in candidates if c.ip != args.host]
    else:
        primary = candidates[0] if candidates else None

    active_cats = [c.network_category for c in candidates if c.network_category]
    fw = check_windows_firewall(args.port, active_cats)

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_local_web = pool.submit(probe_http, f"http://127.0.0.1:{args.port}/", timeout=args.timeout)
        f_lan_web = (
            pool.submit(probe_http, f"http://{primary.ip}:{args.port}/", timeout=args.timeout)
            if primary
            else None
        )
        f_lan_caps = (
            pool.submit(
                probe_http,
                f"http://{primary.ip}:{args.port}/api/v1/capabilities",
                timeout=args.timeout,
                parse_json=True,
            )
            if primary
            else None
        )
        f_direct_api = pool.submit(
            probe_http,
            f"http://127.0.0.1:{args.api_port}/api/v1/capabilities",
            timeout=args.timeout,
            parse_json=True,
        )
        local_web = f_local_web.result()
        lan_web = f_lan_web.result() if f_lan_web else None
        lan_caps = f_lan_caps.result() if f_lan_caps else None
        direct_api_caps = f_direct_api.result()

    phone_url = f"http://{primary.ip}:{args.port}/" if primary else ""

    summary = {
        "phone_url": phone_url,
        "primary_lan": asdict(primary) if primary else None,
        "lan_candidates": [asdict(c) for c in candidates],
        "filtered_adapters": [asdict(f) for f in filtered],
        "firewall": asdict(fw),
        "probes": {
            "local_web": asdict(local_web),
            "lan_web": asdict(lan_web) if lan_web else None,
            "lan_same_origin_api": asdict(lan_caps) if lan_caps else None,
            "local_direct_api": asdict(direct_api_caps),
        },
    }

    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if (primary and local_web.ok and lan_web and lan_web.ok) else 1

    # Ensure UTF-8 output on Windows consoles when possible
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    print("=" * 64)
    print("  PetMind 中国大陆直连 · 同 Wi-Fi 手机扫码访问助手 (无需 VPN)")
    print("=" * 64)

    if not primary:
        print("\n[!] 未检测到可用的局域网 IPv4 地址（已自动排除 127.* / 169.254.* / Clash 198.18.*）。")
        print("    请确认电脑已连接 Wi-Fi 或路由器网线，或通过 --host <LAN_IP> 手动指定。")
        return 1

    print(f"\n[1] 手机访问地址 (推荐优先使用):")
    print(f"    {phone_url}")
    if len(candidates) > 1:
        print("    其他可用局域网网卡:")
        for cand in candidates:
            tag = "Wi-Fi" if cand.is_wifi else "LAN"
            cat = f" · {cand.network_category}" if cand.network_category else ""
            print(f"      - http://{cand.ip}:{args.port}/  ({cand.interface} [{tag}{cat}])")

    clash_filtered = [f for f in filtered if "198.18" in f.reason or "virtual" in f.reason]
    if clash_filtered:
        shown = ", ".join(f"{f.interface}({f.ip})" for f in clash_filtered[:4])
        print(f"    已自动忽略代理/虚拟网卡: {shown}")

    print(f"\n[2] Windows 防火墙入站状态 (TCP {args.port}):")
    if fw.supported:
        prof_str = ", ".join(f"{k}={'ON' if v else 'OFF'}" for k, v in fw.profiles_enabled.items())
        if prof_str:
            print(f"    防火墙开关: {prof_str}")
        if fw.active_categories:
            print(f"    当前网卡配置: {', '.join(fw.active_categories)}")
        if fw.port_allowed is True:
            print(f"    [OK] 入站 TCP {args.port} 已放行。")
        elif fw.port_allowed is False:
            print(f"    [!] 入站 TCP {args.port} 当前被防火墙拦截 ({', '.join(fw.blocked_profiles)})！")
            print("    请以【管理员身份】打开 PowerShell 执行以下一行命令放行：")
            print(f"      {fw.fix_command}")
        else:
            print(f"    [?] 无法确认防火墙状态: {fw.note}")
    else:
        print(f"    {fw.note}")

    print("\n[3] 本地与局域网服务连通性检查 (已绕过系统代理):")
    print(f"    - 本机网页 {local_web.url} : {'OK' if local_web.ok else 'FAIL'} ({local_web.status or local_web.error})")
    if lan_web:
        print(f"    - 局域网网页 {lan_web.url} : {'OK' if lan_web.ok else 'FAIL'} ({lan_web.status or lan_web.error})")
    if lan_caps:
        cap_info = ""
        if lan_caps.ok and isinstance(lan_caps.detail, dict):
            d = lan_caps.detail
            cap_info = f" provider={d.get('provider')} tier={d.get('pain_model_tier')} device={d.get('device')}"
        print(
            f"    - 局域网同源 API {lan_caps.url} : "
            f"{'OK' if lan_caps.ok else 'FAIL'} ({lan_caps.status or lan_caps.error}){cap_info}"
        )

    if local_web.ok and lan_web and not lan_web.ok:
        print("\n    [诊断] 本机 127.0.0.1 可通，但局域网 IP 拒绝连接！")
        print("           请使用 LAN 模式重启 PetMind：")
        print(f"             python scripts/run_dev.py --lan --web-port {args.port}")
    elif not local_web.ok:
        print("\n    [诊断] PetMind 尚未运行。请先在项目根目录启动：")
        print(f"             python scripts/run_dev.py --lan --web-port {args.port}")
    elif lan_web and lan_web.ok and lan_caps and not lan_caps.ok:
        print("\n    [诊断] 网页已可达，但同源 /api/v1/capabilities 未通过。")
        if direct_api_caps.ok:
            print(f"           直连后端 127.0.0.1:{args.api_port} 正常；请确认 serve_web.py 已启用同源代理。")
        else:
            print("           后端 API 未就绪，请检查 run_dev.py 启动日志。")

    if not args.no_qr:
        print(f"\n[4] 手机相机直接扫码打开 ({phone_url}):")
        print("    (请确保手机与电脑连接同一 Wi-Fi，无需开启 VPN)\n")
        try:
            use_ascii = args.ascii or (not _supports_unicode_stdout())
            qr_art = render_qr_terminal(phone_url, quiet_zone=2, ascii_only=use_ascii)
            for line in qr_art.splitlines():
                print("    " + line)
        except Exception as exc:
            print(f"    [QR 渲染回退] 请手动在手机浏览器输入：{phone_url} ({exc})")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
