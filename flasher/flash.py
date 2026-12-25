#!/usr/bin/env python3
"""Cardputer Adv firmware flasher: CLI + local web UI."""

from __future__ import annotations

import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
WEB = ROOT / "web"
ESPTOOL_CANDIDATES = (
    REPO / ".venv" / "bin" / "esptool",
    ROOT / ".venv" / "bin" / "esptool",
    Path.home() / "cardputer-adv" / ".venv" / "bin" / "esptool",
)
HOST = "127.0.0.1"
PORT = int(os.environ.get("FLASH_UI_PORT", "8790"))
MAX_BYTES = 32 * 1024 * 1024
UA = "CardputerFlasher/1.2 (+https://github.com/msrexe/cardputer-adv)"
MARKET_CACHE_SEC = 600
APP_DESC_MAGIC = 0xABCD5432
PROBE_CACHE_SEC = 45
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)%")
FLASH_VENDORS = {
    "20": "XMC",
    "ef": "Winbond",
    "c8": "GigaDevice",
    "1c": "EON",
    "a1": "Fudan",
    "68": "Boya",
    "5e": "Zbit",
    "0b": "XTX",
}

_job_lock = threading.Lock()
_hw_lock = threading.Lock()
_job = {
    "running": False,
    "ok": None,
    "log": [],
    "started": 0.0,
    "progress": 0,
}
_probe_cache: dict | None = None
_probe_at = 0.0
_market_cache: dict | None = None
_market_at = 0.0

MARKETPLACE = [
    {
        "id": "user-demo",
        "name": "User Demo",
        "vendor": "M5Stack",
        "category": "Official",
        "board": "Cardputer ADV",
        "summary": "Factory firmware with the stock launcher, keyboard, media, and device utilities.",
        "repo": "m5stack/M5Cardputer-UserDemo",
        "asset": "K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin",
        "homepage": "https://github.com/m5stack/M5Cardputer-UserDemo/releases",
        "fallback_url": "https://github.com/m5stack/M5Cardputer-UserDemo/releases/download/ADV-V0.3/K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin",
        "fallback_version": "ADV-V0.3",
        "fallback_size": 2690480,
    },
    {
        "id": "launcher",
        "name": "Launcher",
        "vendor": "bmorcelli",
        "category": "Utility",
        "board": "Cardputer / ADV",
        "summary": "On-device firmware manager for installing and switching Cardputer images from SD or OTA.",
        "repo": "bmorcelli/Launcher",
        "asset": "Launcher-m5stack-cardputer.bin",
        "homepage": "https://github.com/bmorcelli/Launcher/releases",
        "fallback_url": "https://github.com/bmorcelli/Launcher/releases/download/3.1.0/Launcher-m5stack-cardputer.bin",
        "fallback_version": "3.1.0",
        "fallback_size": 1386928,
    },
    {
        "id": "bruce",
        "name": "Bruce",
        "vendor": "Bruce Devices",
        "category": "Toolkit",
        "board": "Cardputer / ADV",
        "summary": "Popular multi-tool firmware with wireless, infrared, RFID, and USB utilities.",
        "repo": "BruceDevices/firmware",
        "asset": "Bruce-m5stack-cardputer.bin",
        "homepage": "https://github.com/BruceDevices/firmware/releases",
        "fallback_url": "https://github.com/BruceDevices/firmware/releases/download/1.17/Bruce-m5stack-cardputer.bin",
        "fallback_version": "1.17",
        "fallback_size": 4564256,
        "note": "Release 1.17 has reported Wi-Fi and memory issues on Cardputer ADV.",
    },
    {
        "id": "marauder",
        "name": "ESP32 Marauder",
        "vendor": "justcallmekoko",
        "category": "Wireless",
        "board": "Cardputer ADV",
        "summary": "Wi-Fi and Bluetooth research firmware with a dedicated Cardputer ADV build.",
        "repo": "justcallmekoko/ESP32Marauder",
        "asset_suffix": "_m5cardputer_adv.bin",
        "homepage": "https://github.com/justcallmekoko/ESP32Marauder/releases",
        "fallback_url": "https://github.com/justcallmekoko/ESP32Marauder/releases/download/v1.22.0/esp32_marauder_v1_22_0_20261223_m5cardputer_adv.bin",
        "fallback_version": "v1.22.0",
        "fallback_size": 1789088,
    },
    {
        "id": "microhydra",
        "name": "MicroHydra",
        "vendor": "echo-lalia",
        "category": "Development",
        "board": "Cardputer ADV",
        "summary": "MicroPython environment and app launcher. The ADV image currently ships as a preview build.",
        "repo": "echo-lalia/MicroHydra",
        "tag": "v2.6-preview",
        "asset": "CARDPUTER_ADV.bin",
        "homepage": "https://github.com/echo-lalia/MicroHydra/releases",
        "fallback_url": "https://github.com/echo-lalia/MicroHydra/releases/download/v2.6-preview/CARDPUTER_ADV.bin",
        "fallback_version": "v2.6-preview",
        "fallback_size": 2433920,
        "note": "Preview release: keyboard and IMU support landed, audio is still incomplete.",
    },
    {
        "id": "evil-cardputer",
        "name": "Evil Cardputer",
        "vendor": "Evil-M5Project",
        "category": "Toolkit",
        "board": "Cardputer / ADV",
        "summary": "Modular multi-radio firmware packaged as a full Cardputer image.",
        "repo": "7h30th3r0n3/Evil-M5Project",
        "asset_prefix": "evil-cardputer-",
        "asset_suffix": "-full.bin",
        "homepage": "https://github.com/7h30th3r0n3/Evil-M5Project/releases",
        "fallback_url": "https://github.com/7h30th3r0n3/Evil-M5Project/releases/download/v2.0.0/evil-cardputer-v2.0.0-full.bin",
        "fallback_version": "v2.0.0",
        "fallback_size": 8388608,
    },
    {
        "id": "nemo",
        "name": "Nemo",
        "vendor": "n0xa",
        "category": "Toolkit",
        "board": "Cardputer / ADV",
        "summary": "Compact portal-style firmware maintained for Cardputer and Cardputer ADV.",
        "repo": "n0xa/m5stick-nemo",
        "asset_suffix": "-M5Cardputer.bin",
        "homepage": "https://github.com/n0xa/m5stick-nemo/releases",
        "fallback_url": "https://github.com/n0xa/m5stick-nemo/releases/download/v3.2.2/M5Nemo-v3.2.2-M5Cardputer.bin",
        "fallback_version": "v3.2.2",
        "fallback_size": 2324336,
    },
    {
        "id": "ghostesp",
        "name": "GhostESP",
        "vendor": "GhostESP Revival",
        "category": "Wireless",
        "board": "Cardputer ADV",
        "summary": "Wireless toolkit with a Cardputer ADV package. The station extracts the merged image from the zip.",
        "repo": "GhostESP-Revival/GhostESP",
        "asset": "CardputerADV.zip",
        "homepage": "https://github.com/GhostESP-Revival/GhostESP/releases",
        "fallback_url": "https://github.com/GhostESP-Revival/GhostESP/releases/download/v2.2.2/CardputerADV.zip",
        "fallback_version": "v2.2.2",
        "fallback_size": 17263614,
    },
    {
        "id": "circuitpython",
        "name": "CircuitPython",
        "vendor": "Adafruit",
        "category": "Development",
        "board": "Cardputer",
        "summary": "Python runtime for the original Cardputer board target, useful for scripting and experiments.",
        "url": "https://downloads.circuitpython.org/bin/m5stack_cardputer/en_US/adafruit-circuitpython-m5stack_cardputer-en_US-11.0.1.bin",
        "version": "11.0.1",
        "homepage": "https://circuitpython.org/board/m5stack_cardputer/",
        "note": "Built for the original Cardputer target, not a dedicated ADV board image.",
    },
]


def short_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    for key in ("rscd", "response-content-disposition"):
        for value in qs.get(key, []):
            match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', value, flags=re.I)
            if match:
                return urllib.parse.unquote(match.group(1).strip())
    name = Path(urllib.parse.unquote(parsed.path)).name
    if name and "." in name:
        return name
    return parsed._replace(query="", fragment="").geturl() or url


def log(msg: str) -> None:
    line = msg.rstrip()
    print(line, flush=True)
    with _job_lock:
        if line.startswith("Writing at") and _job["log"] and _job["log"][-1].startswith("Writing at"):
            _job["log"][-1] = line
        else:
            _job["log"].append(line)
        if len(_job["log"]) > 400:
            _job["log"] = _job["log"][-400:]
        match = PROGRESS_RE.search(line)
        if match and "Writing at" in line:
            try:
                _job["progress"] = min(90, int(float(match.group(1)) * 0.9))
            except ValueError:
                pass
        elif line.startswith("Wrote "):
            _job["progress"] = 92
        elif "Hash of data verified" in line:
            _job["progress"] = 97
        if line.startswith("Install complete"):
            _job["progress"] = 100


def find_ports() -> list[str]:
    ports = []
    for pattern in ("/dev/cu.usbmodem*", "/dev/cu.usbserial*", "/dev/cu.wchusbserial*"):
        ports.extend(sorted(Path("/dev").glob(pattern.split("/dev/")[-1])))
    return [str(p) for p in ports]


def esptool_bin() -> str:
    for candidate in ESPTOOL_CANDIDATES:
        if candidate.exists():
            return str(candidate)
    return "esptool"


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r", "")


def human_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def detect_image(data: bytes) -> tuple[str, str]:
    if len(data) > 0x8002 and data[0x8000:0x8002] == b"\xaa\x50":
        return "0x0", "merged"
    if data[:1] == b"\xe9":
        return "0x10000", "app"
    return "0x0", "unknown"


def cstr(buf: bytes) -> str:
    return buf.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def parse_app_desc(blob: bytes, base: int = 0) -> dict | None:
    magic = struct.pack("<I", APP_DESC_MAGIC)
    end = min(len(blob), base + 0x20000) if base else len(blob)
    idx = blob.find(magic, base, end)
    if idx < 0 and base:
        idx = blob.find(magic, base)
    if idx < 0 and not base:
        idx = blob.find(magic)
    if idx < 0 or idx + 144 > len(blob):
        return None
    desc = blob[idx : idx + 256]
    version = cstr(desc[16:48])
    project = cstr(desc[48:80])
    built_time = cstr(desc[80:96])
    built_date = cstr(desc[96:112])
    idf = cstr(desc[112:144])
    if not project and not version:
        return None
    return {
        "version": version,
        "project": project,
        "time": built_time,
        "date": built_date,
        "idf": idf,
        "build": " ".join(x for x in (built_date, built_time) if x),
    }


def parse_partitions(blob: bytes, table_off: int = 0x8000) -> list[str]:
    names: list[str] = []
    if len(blob) < table_off + 32:
        return names
    pt = blob[table_off : table_off + 0xC00]
    for i in range(0, len(pt), 32):
        entry = pt[i : i + 32]
        if entry[:2] != b"\xaa\x50":
            break
        name = cstr(entry[12:28])
        if name:
            names.append(name)
    return names


def identify_firmware(blob: bytes | None, source: str = "") -> tuple[str, str]:
    text = (source or "").lower()
    checks = [
        ("user demo", "User Demo", ("userdemo", "cardputer-adv-userdemo", "k132-adv")),
        ("bruce", "Bruce", ("bruce-m5stack-cardputer", "bruce")),
        ("launcher", "Launcher", ("launcher-m5stack-cardputer",)),
        ("marauder", "ESP32 Marauder", ("m5cardputer_adv", "esp32_marauder")),
        ("microhydra", "MicroHydra", ("cardputer_adv.bin", "microhydra")),
        ("evil", "Evil Cardputer", ("evil-cardputer",)),
        ("nemo", "Nemo", ("m5nemo", "m5cardputer.bin")),
        ("ghostesp", "GhostESP", ("cardputeradv.zip", "ghost")),
        ("circuitpython", "CircuitPython", ("circuitpython-m5stack_cardputer",)),
    ]
    for _key, title, needles in checks:
        if any(n in text for n in needles):
            return title, ""
    if not blob:
        return "", ""
    blob_checks = [
        (b"bruce.computer", "Bruce"),
        (b"Bruce v", "Bruce"),
        (b"Ghost_ESP", "GhostESP"),
        (b"MicroHydra", "MicroHydra"),
        (b"M5Nemo", "Nemo"),
        (b"Evil-M5Project", "Evil Cardputer"),
        (b"ESP32 Marauder", "ESP32 Marauder"),
        (b"CircuitPython", "CircuitPython"),
        (b"bmorcelli", "Launcher"),
    ]
    for needle, title in blob_checks:
        if needle in blob:
            return title, ""
    return "", ""


def firmware_view(desc: dict | None, blob: bytes | None = None, source: str = "") -> dict:
    hint = ""
    title = "Unknown firmware"
    subtitle = "Application descriptor could not be read."
    known, _known_hint = identify_firmware(blob, source)
    if desc:
        project = desc.get("project") or "firmware"
        version = desc.get("version") or ""
        title = f"{project} {version}".strip()
        subtitle = f"Build {desc.get('build') or 'unknown'}"
        official = "cardputer-adv" in project.lower() or (blob is not None and b"CardputerADV" in blob)
        if blob and official:
            # The app descriptor keeps a git describe like ADV-V0.2-..., while the
            # on-screen package label is a separate V0.3 / V0.2 string.
            if b"V0.3" in blob:
                title = "User Demo V0.3"
                hint = "ADV-V0.3"
                subtitle = f"Official package · internal version {version}" if version else "Official Cardputer ADV User Demo"
            elif b"\x00V0.2\x00" in blob:
                title = "User Demo V0.2"
                hint = "ADV-V0.2"
                subtitle = f"Official package · internal version {version}" if version else subtitle
        if known and not title.startswith("User Demo"):
            pretty_version = version if version and not version.startswith("idf-") else ""
            title = f"{known} {pretty_version}".strip()
            if desc.get("build"):
                subtitle = f"{project} · build {desc.get('build')}"
        if not hint and version:
            hint = version
    elif known:
        title = known
        subtitle = "Identified from firmware contents."
    return {
        "title": title,
        "subtitle": subtitle,
        "project": (desc or {}).get("project") or "",
        "version": (desc or {}).get("version") or "",
        "build": (desc or {}).get("build") or "",
        "idf": (desc or {}).get("idf") or "",
        "hint": hint,
    }


def github_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def pick_release_asset(assets: list[dict], item: dict | None = None) -> dict | None:
    names = []
    for asset in assets:
        name = str(asset.get("name", ""))
        low = name.lower()
        if not (low.endswith(".bin") or low.endswith(".zip")):
            continue
        if item:
            if item.get("asset") and name != item["asset"]:
                continue
            if item.get("asset_prefix") and not name.startswith(item["asset_prefix"]):
                continue
            if item.get("asset_suffix") and not name.endswith(item["asset_suffix"]):
                continue
        names.append(asset)
    if not names:
        return None
    names.sort(
        key=lambda a: (
            "cardputer" not in a["name"].lower() and "adv" not in a["name"].lower(),
            "0x0" not in a["name"].lower() and "merged" not in a["name"].lower(),
            a["name"],
        )
    )
    return names[0]


def github_release_bin(url: str) -> str | None:
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 6 and parts[2] == "releases" and parts[3] == "download":
        return None
    if len(parts) >= 5 and parts[2] == "releases" and parts[3] == "tag":
        owner, repo, tag = parts[0], parts[1], parts[4]
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}"
    elif len(parts) == 3 and parts[2] == "releases":
        owner, repo = parts[0], parts[1]
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    elif len(parts) == 4 and parts[2] == "releases" and parts[3] == "latest":
        owner, repo = parts[0], parts[1]
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    else:
        return None
    data = github_json(api)
    asset = pick_release_asset(data.get("assets") or [])
    if not asset:
        raise RuntimeError("No .bin or .zip asset found in the GitHub release")
    return asset["browser_download_url"]


def extract_bin_link(page_url: str, html: str) -> str | None:
    hrefs = re.findall(r'href=["\']([^"\']+\.bin[^"\']*)["\']', html, flags=re.I)
    abs_urls = [urllib.parse.urljoin(page_url, h) for h in hrefs]
    if not abs_urls:
        return None
    abs_urls.sort(key=lambda u: (("0x0" not in u.lower()), u))
    return abs_urls[0]


def extract_zip_image(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [info.filename for info in zf.infolist() if not info.is_dir()]
        preferred = []
        for name in names:
            low = Path(name).name.lower()
            if not low.endswith(".bin"):
                continue
            preferred.append(name)
        if not preferred:
            raise RuntimeError("Zip archive does not contain a .bin image")
        preferred.sort(
            key=lambda name: (
                Path(name).name.lower() != "merged.bin",
                "0x0" not in Path(name).name.lower(),
                "firmware" not in Path(name).name.lower(),
                Path(name).name,
            )
        )
        chosen = preferred[0]
        payload = zf.read(chosen)
        if len(payload) > MAX_BYTES:
            raise RuntimeError("Extracted image is larger than 32 MB")
        return payload


def materialize_image(data: bytes) -> bytes:
    if data[:2] == b"PK":
        return extract_zip_image(data)
    return data


def download(url: str, quiet: bool = False) -> tuple[Path, str]:
    raw = url.strip()
    if not raw:
        raise RuntimeError("URL is empty")

    local = Path(raw).expanduser()
    if local.is_file():
        data = materialize_image(local.read_bytes())
        if len(data) > MAX_BYTES:
            raise RuntimeError("File is larger than 32 MB")
        tmp = Path(tempfile.mkstemp(prefix="cardputer-", suffix=".bin")[1])
        tmp.write_bytes(data)
        return tmp, str(local)

    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise RuntimeError("Only http/https URLs or a local .bin/.zip path are accepted")

    resolved = github_release_bin(raw) or raw
    if resolved != raw and not quiet:
        log(f"GitHub release -> {resolved}")

    req = urllib.request.Request(resolved, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            final_url = resp.geturl()
            data = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Download failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Download failed: {exc.reason}") from exc

    if len(data) > MAX_BYTES:
        raise RuntimeError("File is larger than 32 MB")

    looks_html = b"<html" in data[:400].lower() or "text/html" in ctype
    if looks_html:
        link = extract_bin_link(final_url, data.decode("utf-8", "replace"))
        if not link:
            raise RuntimeError("This page has no direct .bin link. Paste a direct firmware URL.")
        if not quiet:
            log(f"Found on page -> {link}")
        return download(link, quiet=quiet)

    data = materialize_image(data)
    tmp = Path(tempfile.mkstemp(prefix="cardputer-", suffix=".bin")[1])
    tmp.write_bytes(data)
    return tmp, final_url


def resolve_market_item(item: dict) -> dict:
    resolved = {
        "id": item["id"],
        "name": item["name"],
        "vendor": item["vendor"],
        "category": item["category"],
        "board": item["board"],
        "summary": item["summary"],
        "note": item.get("note") or "",
        "homepage": item.get("homepage") or "",
        "version": item.get("version") or "",
        "url": item.get("url") or "",
        "asset": item.get("asset") or "",
        "size": 0,
        "size_h": "",
        "published": "",
        "error": "",
    }
    try:
        if item.get("url"):
            req = urllib.request.Request(item["url"], method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                size = int(resp.headers.get("Content-Length") or 0)
            resolved["size"] = size
            resolved["size_h"] = human_size(size) if size else ""
            return resolved

        repo = item["repo"]
        if item.get("tag"):
            api = f"https://api.github.com/repos/{repo}/releases/tags/{item['tag']}"
        else:
            api = f"https://api.github.com/repos/{repo}/releases/latest"
        data = github_json(api)
        asset = pick_release_asset(data.get("assets") or [], item)
        if not asset:
            raise RuntimeError("Matching Cardputer asset was not found")
        resolved["version"] = data.get("tag_name") or resolved["version"]
        resolved["published"] = (data.get("published_at") or "")[:10]
        resolved["asset"] = asset.get("name") or ""
        resolved["url"] = asset.get("browser_download_url") or ""
        resolved["size"] = int(asset.get("size") or 0)
        resolved["size_h"] = human_size(resolved["size"]) if resolved["size"] else ""
        resolved["homepage"] = data.get("html_url") or resolved["homepage"]
    except Exception as exc:  # noqa: BLE001
        if item.get("fallback_url"):
            resolved["url"] = item["fallback_url"]
            resolved["version"] = item.get("fallback_version") or resolved["version"]
            resolved["size"] = int(item.get("fallback_size") or 0)
            resolved["size_h"] = human_size(resolved["size"]) if resolved["size"] else ""
            resolved["asset"] = item.get("asset") or resolved["asset"]
            resolved["error"] = ""
        else:
            resolved["error"] = str(exc).strip()[:180]
    return resolved


def marketplace(refresh: bool = False) -> dict:
    global _market_cache, _market_at
    now = time.time()
    if not refresh and _market_cache and now - _market_at < MARKET_CACHE_SEC:
        return dict(_market_cache)
    items = [resolve_market_item(item) for item in MARKETPLACE]
    payload = {"ok": True, "items": items, "updated_at": datetime.now().strftime("%H:%M:%S")}
    _market_cache = payload
    _market_at = now
    return dict(payload)


def preview_firmware(url: str) -> dict:
    tmp = None
    try:
        tmp, resolved = download(url, quiet=True)
        data = tmp.read_bytes()
        offset, kind = detect_image(data)
        app_base = 0x10000 if kind == "merged" else 0
        desc = parse_app_desc(data, app_base)
        view = firmware_view(desc, data, resolved)
        return {
            "ok": True,
            "resolved": resolved,
            "size": len(data),
            "size_h": human_size(len(data)),
            "kind": kind,
            "offset": offset,
            "title": view["title"],
            "project": view["project"],
            "version": view["version"],
            "build": view["build"],
            "idf": view["idf"],
        }
    finally:
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def run_esptool(args: list[str], timeout: int = 40) -> str:
    cmd = [esptool_bin(), *args]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    out = strip_ansi(proc.stdout or "")
    if proc.returncode != 0:
        raise RuntimeError(out.strip() or f"esptool exit code {proc.returncode}")
    return out


def field(text: str, label: str) -> str:
    match = re.search(rf"^{re.escape(label)}\s*(.+)$", text, flags=re.M)
    return match.group(1).strip() if match else ""


def usb_info() -> dict:
    try:
        proc = subprocess.run(
            ["system_profiler", "SPUSBDataType"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    text = proc.stdout or ""
    block = ""
    capture = False
    for line in text.splitlines():
        if "USB JTAG/serial debug unit" in line or "USB Serial" in line:
            capture = True
            block = line + "\n"
            continue
        if capture:
            if line.startswith("        ") or line.startswith("          "):
                block += line + "\n"
            elif line.strip() == "":
                continue
            else:
                if "Serial Number" in block or "Product ID" in block:
                    break
                capture = False
                block = ""
    info = {}
    for key, dest in (
        ("Serial Number", "usb_serial"),
        ("Speed", "usb_speed"),
        ("Manufacturer", "usb_manufacturer"),
        ("Product ID", "usb_pid"),
        ("Vendor ID", "usb_vid"),
    ):
        match = re.search(rf"{key}:\s*(.+)", block)
        if match:
            info[dest] = match.group(1).strip()
    return info


def pick_port(port: str | None) -> str:
    ports = find_ports()
    if port:
        if port not in ports and not Path(port).exists():
            raise RuntimeError(f"Port not found: {port}")
        return port
    if not ports:
        raise RuntimeError("Cardputer not found. Connect USB; if needed, power off and hold G0 to enter download mode.")
    return ports[0]


def probe_device(port: str | None = None, refresh: bool = False) -> dict:
    global _probe_cache, _probe_at
    now = time.time()
    ports = find_ports()
    if not ports and not (port and Path(port).exists()):
        result = {
            "ok": True,
            "connected": False,
            "error": "The device is not visible over USB.",
            "probed_at": datetime.now().strftime("%H:%M:%S"),
        }
        _probe_cache = result
        _probe_at = now
        return result

    use_port = pick_port(port)
    if (
        not refresh
        and _probe_cache
        and _probe_cache.get("connected")
        and _probe_cache.get("port") == use_port
        and now - _probe_at < PROBE_CACHE_SEC
    ):
        cached = dict(_probe_cache)
        cached["cached"] = True
        return cached

    with _job_lock:
        flashing = _job["running"]
    if flashing:
        if _probe_cache:
            cached = dict(_probe_cache)
            cached["busy"] = True
            cached["error"] = "The device cannot be read while an install is running."
            return cached
        return {"ok": False, "connected": True, "error": "The device cannot be read while an install is running."}

    if not _hw_lock.acquire(timeout=20):
        if _probe_cache:
            cached = dict(_probe_cache)
            cached["busy"] = True
            cached["cached"] = True
            return cached
        return {
            "ok": False,
            "connected": True,
            "busy": True,
            "error": "The device is busy.",
        }

    dump = Path(tempfile.mkstemp(prefix="cardputer-probe-", suffix=".bin")[1])
    try:
        flash_txt = run_esptool(
            ["--chip", "esp32s3", "--port", use_port, "--after", "no-reset", "flash-id"]
        )
        sec_txt = run_esptool(
            ["--chip", "esp32s3", "--port", use_port, "--after", "no-reset", "get-security-info"]
        )
        run_esptool(
            [
                "--chip",
                "esp32s3",
                "--port",
                use_port,
                "--after",
                "hard-reset",
                "read-flash",
                "0x0",
                "0xA0000",
                str(dump),
            ],
            timeout=70,
        )
        blob = dump.read_bytes() if dump.exists() else b""
        desc = parse_app_desc(blob, 0x10000) or parse_app_desc(blob, 0)
        parts = parse_partitions(blob)
        usb = usb_info()
        vendor = field(flash_txt, "Manufacturer:")
        vendor_key = vendor.lower().replace("0x", "")
        flash_type = field(flash_txt, "Flash type set in eFuse:")
        flash_volt = field(flash_txt, "Flash voltage set by eFuse:")
        flash_dev = field(flash_txt, "Device:")
        fw = firmware_view(desc, blob)
        result = {
            "ok": True,
            "connected": True,
            "cached": False,
            "port": use_port,
            "chip": field(flash_txt, "Chip type:"),
            "features": field(flash_txt, "Features:"),
            "crystal": field(flash_txt, "Crystal frequency:"),
            "usb_mode": field(flash_txt, "USB mode:"),
            "mac": field(flash_txt, "MAC:"),
            "flash_size": field(flash_txt, "Detected flash size:"),
            "flash_vendor": f"{FLASH_VENDORS.get(vendor_key, 'unknown')} ({vendor})" if vendor else "",
            "flash_device": flash_dev,
            "flash_type": " · ".join(x for x in (flash_type, flash_volt, f"device {flash_dev}" if flash_dev else "") if x),
            "secure_boot": field(sec_txt, "Secure Boot:") or "unknown",
            "flash_encryption": field(sec_txt, "Flash Encryption:") or "unknown",
            "partitions": ", ".join(parts) if parts else "",
            "usb_serial": usb.get("usb_serial", ""),
            "usb_speed": usb.get("usb_speed", ""),
            "firmware": fw,
            "probed_at": datetime.now().strftime("%H:%M:%S"),
        }
        if result["usb_speed"]:
            result["usb_mode"] = " · ".join(x for x in (result["usb_mode"], result["usb_speed"]) if x)
        _probe_cache = result
        _probe_at = time.time()
        return result
    except Exception as exc:  # noqa: BLE001
        result = {
            "ok": False,
            "connected": True,
            "port": use_port,
            "error": str(exc).strip()[:400],
            "firmware": {
                "title": "Device could not be read",
                "subtitle": "Enter download mode and try again: power off, hold G0, then plug in USB.",
            },
            "probed_at": datetime.now().strftime("%H:%M:%S"),
        }
        try:
            run_esptool(["--chip", "esp32s3", "--port", use_port, "--after", "hard-reset", "read-mac"], timeout=15)
        except Exception:
            pass
        return result
    finally:
        _hw_lock.release()
        if dump.exists():
            try:
                dump.unlink()
            except OSError:
                pass


def flash_file(bin_path: Path, port: str | None = None) -> None:
    use_port = pick_port(port)
    data = bin_path.read_bytes()
    offset, kind = detect_image(data)
    log(f"Port: {use_port}")
    log(f"Size: {len(data)} bytes")
    log(f"Image: {kind}, write address {offset}")

    cmd = [
        esptool_bin(),
        "--chip",
        "esp32s3",
        "--port",
        use_port,
        "--baud",
        "921600",
        "write-flash",
        offset,
        str(bin_path),
    ]
    log(" ".join(cmd))
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = strip_ansi(line).rstrip()
        if clean:
            log(clean)
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"esptool exit code {code}")
    log("Install complete.")


def run_job(url: str, port: str | None = None) -> None:
    global _probe_cache, _probe_at
    tmp = None
    acquired = _hw_lock.acquire(timeout=60)
    try:
        if not acquired:
            raise RuntimeError("Device is busy, try again shortly")
        log(f"Source: {url}")
        tmp, resolved = download(url)
        log(f"Downloaded: {short_url(resolved)}")
        flash_file(tmp, port=port)
        _probe_cache = None
        _probe_at = 0.0
        with _job_lock:
            _job["ok"] = True
            _job["progress"] = 100
    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {exc}")
        with _job_lock:
            _job["ok"] = False
    finally:
        if acquired:
            _hw_lock.release()
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        with _job_lock:
            _job["running"] = False


MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json(404, {"ok": False, "error": "not found"})
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(path.suffix, "application/octet-stream"))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path == "/":
            self._file(WEB / "index.html")
            return
        if path.startswith("/web/"):
            rel = path[len("/web/") :]
            target = (WEB / rel).resolve()
            if WEB.resolve() not in target.parents and target != WEB.resolve():
                self._json(403, {"ok": False, "error": "forbidden"})
                return
            self._file(target)
            return
        if path == "/api/ports":
            self._json(200, {"ports": find_ports()})
            return
        if path == "/api/job":
            with _job_lock:
                self._json(200, dict(_job))
            return
        if path == "/api/device":
            refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            port = (qs.get("port") or [""])[0].strip() or None
            try:
                self._json(200, probe_device(port=port, refresh=refresh))
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"ok": False, "connected": False, "error": str(exc)})
            return
        if path == "/api/marketplace":
            refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            try:
                self._json(200, marketplace(refresh=refresh))
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"ok": False, "error": str(exc), "items": []})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def _read_json(self) -> dict | None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "error": "invalid json"})
            return None

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/preview":
            data = self._read_json()
            if data is None:
                return
            url = str(data.get("url", "")).strip()
            if not url:
                self._json(400, {"ok": False, "error": "url is required"})
                return
            try:
                self._json(200, preview_firmware(url))
            except Exception as exc:  # noqa: BLE001
                self._json(400, {"ok": False, "error": str(exc)})
            return
        if parsed.path != "/api/flash":
            self._json(404, {"ok": False, "error": "not found"})
            return
        data = self._read_json()
        if data is None:
            return
        url = str(data.get("url", "")).strip()
        port = str(data.get("port", "")).strip() or None
        if not url:
            self._json(400, {"ok": False, "error": "url is required"})
            return
        with _job_lock:
            if _job["running"]:
                self._json(409, {"ok": False, "error": "An install is already running"})
                return
            _job["running"] = True
            _job["ok"] = None
            _job["log"] = []
            _job["started"] = time.time()
            _job["progress"] = 0
        threading.Thread(target=run_job, args=(url, port), daemon=True).start()
        self._json(200, {"ok": True})


def serve() -> None:
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Cardputer firmware station: http://{HOST}:{PORT}")
    httpd.serve_forever()


def main() -> None:
    if len(sys.argv) == 1 or sys.argv[1] in ("--ui", "ui"):
        serve()
        return
    url = sys.argv[1]
    port = sys.argv[2] if len(sys.argv) > 2 else None
    with _job_lock:
        _job["running"] = True
        _job["log"] = []
        _job["progress"] = 0
    run_job(url, port)
    if _job["ok"] is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
