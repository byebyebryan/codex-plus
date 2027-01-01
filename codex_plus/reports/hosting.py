"""Bounded report delivery checks and readonly hosting inspection."""

from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
import socket
import subprocess
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from . import catalog
from .config import config_path, load
from .store import CHUNK, MAX_CATALOG, Store, read_file, timestamp


class NoRedirect(HTTPRedirectHandler):
    max_redirections = 2
    max_repeats = 1

    def redirect_request(self, request, fp, code, message, headers, newurl):
        old, new = urlsplit(request.full_url), urlsplit(newurl)
        if (old.scheme == new.scheme and old.netloc == new.netloc
                and old.path.endswith("/index.html") and new.path == old.path[:-len("index.html")]
                and not new.query and not new.fragment):
            return super().redirect_request(request, fp, code, message, headers, newurl)
        raise ValueError("report delivery redirected instead of returning its entrypoint")


class InspectRedirect(HTTPRedirectHandler):
    """Inspect a shortcut's GET response without following any destination."""

    def http_error_302(self, request, fp, code, message, headers):
        return fp

    def redirect_request(self, *args):
        raise ValueError("unexpected report shortcut redirect")


def clean_detail(error):
    return "".join(c if ord(c) >= 32 else " " for c in str(error))[:1024]


def ensure_server(config, path=None):
    """Start or reuse opted-in local hosting; keep a stored report on failure."""
    if not config.server_autostart:
        return None
    from .server import Controller
    try:
        selected = path if path is not None else config_path()
        if load(selected) != config:
            raise ValueError("automatic hosting needs the effective store settings in the selected config file")
        return Controller(config, selected).start(recover_dead=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"state": "unavailable", "detail": clean_detail(error)}


def verify_http(url, expected, *, timeout=5):
    result = {"checked_at": timestamp(), "checked_from": socket.gethostname()}
    started = time.monotonic(); digest = hashlib.sha256(); total = 0
    try:
        request = Request(url, headers={"User-Agent": "codex-plus-report/1", "Accept-Encoding": "identity"})
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
            if response.status != 200:
                raise ValueError("HTTP status was not 200")
            verified_url = response.geturl()
            while True:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError("report delivery exceeded its time bound")
                sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                if sock is not None:
                    sock.settimeout(remaining)
                chunk = response.read1(min(CHUNK, expected["bytes"] - total + 1))
                if not chunk:
                    break
                total += len(chunk)
                if total > expected["bytes"]:
                    raise ValueError("HTTP response exceeds the published entrypoint size")
                digest.update(chunk)
        if total != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
            raise ValueError("HTTP entrypoint bytes do not match the stored report")
        return {**result, "state": "verified", "http_status": 200, "bytes": total, "verified_url": verified_url}
    except (OSError, ValueError, HTTPException) as error:
        return {**result, "state": "unavailable", "detail": clean_detail(error)}



def check_delivery(store, receipt, *, timeout=5):
    if not receipt.get("url"):
        return {"state": "unavailable", "detail": "hosting is unconfigured"}
    try:
        record = store.record(receipt["report_id"])
    except FileNotFoundError:
        return {"state": "unavailable", "detail": "report metadata is no longer available"}
    if record["state"] != "published":
        return {"state": "unavailable", "detail": "report is not published"}
    expected = record["snapshot"]["files"][record["snapshot"]["entrypoint"]]
    start = time.monotonic()
    result = verify_http(receipt["url"], expected, timeout=timeout)
    home = store.config.base_url
    if (not home or not home.startswith("http://") or result.get("verified_url") != receipt["url"]
            or receipt["url"] != home + catalog.relative_url(store.flatten(record))):
        return result
    # A previous server or an external static host may serve only the full
    # address. Never advertise an alias based on a matching prefix alone.
    try:
        path = next(iter(store.short_paths([record])), None)
        remaining = timeout - (time.monotonic() - start)
        if path and remaining > 0:
            short = urljoin(home, path)
            request = Request(short, headers={"User-Agent": "codex-plus-report/1"})
            with build_opener(ProxyHandler({}), InspectRedirect()).open(request, timeout=remaining) as response:
                if (response.status == 302
                        and response.headers.get_all("Location") == [urlsplit(receipt["url"]).path]):
                    result["verified_short_url"] = short
    except (OSError, ValueError, HTTPException):
        pass
    return result


def inspect_hosting(config):
    if not config.base_url:
        return {"state": "unconfigured"}
    store = Store(config)
    if not store.initialized():
        return {"state": "store_absent", "url": config.base_url}
    try:
        expected = read_file(config.data_root / "public/index.html", MAX_CATALOG)
        result = verify_http(config.base_url, expected)
        # A newer built-in server can display the same public inventory using
        # its current layout. External static hosts still serve the original.
        if result["state"] == "unavailable":
            page = store.previous_catalog_view()
            if page is not None:
                alternate = verify_http(config.base_url,
                                        {"bytes": len(page), "sha256": hashlib.sha256(page).hexdigest()})
                if alternate["state"] == "verified":
                    result = dict(alternate, catalog_source="previous_layout")
        return {"url": config.base_url, **result}
    except (OSError, ValueError) as error:
        return {"url": config.base_url, "state": "unavailable", "detail": clean_detail(error)}
