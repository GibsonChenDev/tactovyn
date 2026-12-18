"""Desktop: HTTP calls to the cloud report service."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

#: A free cloud host sleeps when idle and takes about a minute to wake up.
TIMEOUT_SECONDS = 120.0


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any  # parsed JSON, or None


class Unreachable(Exception):
    """No HTTP answer: no network, wrong address, or the service is down."""


#: (method, url, headers, body) -> Reply. Replaced in tests.
Transport = Callable[[str, str, dict[str, str], bytes | None], Reply]


def normalize_url(url: str) -> str | None:
    """The service's base address, or None when it is not acceptable. Plain http is only
    allowed for this computer, so a password never travels unencrypted."""
    parts = urllib.parse.urlsplit(url.strip())
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return None
    if parts.scheme == "http" and not local:
        return None
    if parts.username or parts.password or parts.query or parts.fragment:
        return None
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def http_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Reply:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return Reply(response.status, _json(response.read()))
    except urllib.error.HTTPError as error:
        return Reply(error.code, _json(error.read()))
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Unreachable(str(error)) from error


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def call(
    transport: Transport,
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: Any = None,
) -> Reply:
    headers = {"Accept": "application/json", "User-Agent": "Tactovyn-Desktop"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return transport(method, url, headers, body)
