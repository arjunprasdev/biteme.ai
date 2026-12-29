"""websockets compatibility shim (header kwarg renamed across versions)."""
from __future__ import annotations

import inspect

import websockets


def connect(url: str, headers: dict[str, str], **kw):
    params = inspect.signature(websockets.connect.__init__).parameters
    key = "additional_headers" if "additional_headers" in params else "extra_headers"
    return websockets.connect(url, **{key: headers}, max_size=None, **kw)
