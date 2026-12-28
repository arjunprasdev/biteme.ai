"""Shared plumbing for the B0 Sarvam capability spikes.

Every spike records `Fact`s (capability · exact id/param · value · source · status) in a `Report`, written to
`spikes/out/<name>.json`; `python -m spikes.run_all` merges them into `spikes/out/FACTS.md`, the facts table for
docs/handoff/HANDOFF-B0.md.

Configuration (never printed):
  SARVAM_API_KEY / SARVAM_BASE_URL      else the backend settings (backend/.env), like scripts/smoke_test.py
  SARVAM_WS_URL                         default: SARVAM_BASE_URL with https -> wss
  SARVAM_MANAGED_AGENTS_BASE_URL        default https://chat.sarvam.ai (same variable the SDK reads)
  SPIKE_TLS=auto|truststore|keychain|certifi
      auto (default): `truststore` (OS trust store) when installed, else certifi. Use truststore or keychain
      behind a TLS-inspecting corporate proxy; verification is never disabled.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import ssl
import statistics
import subprocess
import sys
import time
import traceback
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

SPIKES = Path(__file__).resolve().parent
BACKEND = SPIKES.parent
OUT = SPIKES / "out"
DATA = SPIKES / "data"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# Documented facts are taken from the official SDKs, whose clients are generated from Sarvam's API definition
# (docs.sarvam.ai was not reachable from the build network). Cite the file so anyone can re-check it.
SDK = "sarvamai 0.1.54a1"
SDK_MA = "sarvam-managed-agents 0.2.0"
DOCS = "https://docs.sarvam.ai"
MEASURED = "measured (spikes)"


def sdk_src(path: str) -> str:
    return f"{SDK} · sarvamai/{path}"


def ma_src(path: str) -> str:
    return f"{SDK_MA} · sarvam_managed_agents/{path}"


class SpikeError(RuntimeError):
    pass


class NetworkBlocked(SpikeError):
    """A network proxy answered instead of Sarvam; every later call would fail the same way."""


# ---------------------------------------------------------------- config / transport
@dataclass(frozen=True)
class Config:
    api_key: str = field(repr=False)
    base_url: str
    ws_url: str
    agents_base_url: str
    tls: ssl.SSLContext = field(repr=False)

    def headers(self) -> dict[str, str]:
        return {"api-subscription-key": self.api_key}

    def ws_ssl(self, url: str) -> ssl.SSLContext | None:
        return self.tls if url.startswith("wss://") else None


def tls_context() -> ssl.SSLContext:
    mode = os.environ.get("SPIKE_TLS", "auto").strip().lower()
    if mode in ("auto", "truststore"):
        try:
            import truststore
        except ImportError:
            if mode == "truststore":
                raise SpikeError("SPIKE_TLS=truststore but truststore is not installed: pip install truststore")
        else:
            return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if mode == "keychain":
        # macOS system keychain, loaded in memory (what truststore does, without the dependency).
        pem = subprocess.run(["security", "find-certificate", "-a", "-p", "/Library/Keychains/System.keychain",
                              "/System/Library/Keychains/SystemRootCertificates.keychain"],
                             capture_output=True, text=True, check=True).stdout
        ctx = ssl.create_default_context(cadata=pem)
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT  # corporate CAs often lack the key-usage extension
        return ctx
    if mode in ("auto", "certifi"):
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    raise SpikeError(f"Unknown SPIKE_TLS={mode!r} (auto | truststore | keychain | certifi)")


def load_config(*, require_key: bool = True) -> Config:
    key = os.environ.get("SARVAM_API_KEY", "")
    base = os.environ.get("SARVAM_BASE_URL", "")
    if not key or not base:
        try:
            from app.core.config import get_settings
            settings = get_settings()
            key = key or settings.sarvam_api_key
            base = base or settings.sarvam_base_url
        except Exception:  # noqa: BLE001 - backend settings are optional for spikes
            pass
    if require_key and not key:
        raise SpikeError("SARVAM_API_KEY is not set (export it or put it in backend/.env)")
    base = (base or "https://api.sarvam.ai").rstrip("/")
    scheme, _, rest = base.partition("://")
    ws = os.environ.get("SARVAM_WS_URL") or f"{'wss' if scheme == 'https' else 'ws'}://{rest}"
    agents = os.environ.get("SARVAM_MANAGED_AGENTS_BASE_URL") or "https://chat.sarvam.ai"
    return Config(api_key=key, base_url=base, ws_url=ws.rstrip("/"), agents_base_url=agents.rstrip("/"),
                  tls=tls_context())


def http_client(cfg: Config, *, timeout: float = 90) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=cfg.base_url, headers=cfg.headers(), verify=cfg.tls,
                             timeout=httpx.Timeout(timeout, connect=15))


_POLICY = re.compile(r"policy_name'\s*value='([^']+)'")


def check_blocked(status: int, content_type: str, text: str) -> None:
    """Sarvam answers errors as JSON; an HTML 403 comes from a proxy (e.g. a secure web gateway policy)."""
    if status == 403 and "html" in (content_type or "").lower():
        m = _POLICY.search(text or "")
        raise NetworkBlocked(f"HTTP 403 HTML page from a network proxy, not Sarvam (policy: "
                             f"{m.group(1) if m else 'unknown'}). Run from a network that allows *.sarvam.ai.")


@dataclass
class Http:
    status: int
    ms: float
    body: Any
    text: str
    headers: dict[str, str]

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


async def call(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> Http:
    t0 = now_ms()
    r = await client.request(method, path, **kw)
    ms = now_ms() - t0
    ctype = r.headers.get("content-type", "")
    check_blocked(r.status_code, ctype, r.text if "html" in ctype else "")
    body: Any = None
    if "json" in ctype:
        try:
            body = r.json()
        except ValueError:
            body = None
    text = r.text if body is None and not ctype.startswith(("audio/", "application/octet-stream")) else ""
    return Http(r.status_code, round(ms, 1), body, text[:2000], dict(r.headers))


def expect_ok(res: Http, what: str) -> Any:
    if not res.ok:
        raise SpikeError(f"{what}: HTTP {res.status} {short(res.body if res.body is not None else res.text)}")
    return res.body


# ---------------------------------------------------------------- measurement helpers
def now_ms() -> float:
    return time.perf_counter() * 1000


def summarize(values: list[float]) -> dict[str, float]:
    """n, p50, p95, min, max, mean (ms or any unit), rounded to 1 decimal."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return {"n": 0}

    def pct(p: float) -> float:
        k = (len(vals) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(vals) - 1)
        return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)

    return {"n": len(vals), "p50": round(pct(0.5), 1), "p95": round(pct(0.95), 1), "min": round(vals[0], 1),
            "max": round(vals[-1], 1), "mean": round(statistics.fmean(vals), 1)}


def fmt_ms(stats: dict[str, float]) -> str:
    if not stats.get("n"):
        return "n/a"
    return f"p50 {stats['p50']:.0f} ms · p95 {stats['p95']:.0f} ms (n={stats['n']})"


def short(value: Any, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


def load_json(name: str) -> Any:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def load_jsonl(name: str) -> list[dict]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip() and not line.lstrip().startswith("//")]


def validate_schema(value: Any, schema: dict, path: str = "$") -> list[str]:
    """Small JSON-Schema subset (type, properties, required, additionalProperties, items, enum) — enough to check
    structured-output conformance without a jsonschema dependency."""
    errors: list[str] = []
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    expected = schema.get("type")
    if expected:
        py = types.get(expected)
        if py is not None and (not isinstance(value, py) or (expected in ("integer", "number") and isinstance(value, bool))):
            return [f"{path}: expected {expected}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errors += [f"{path}.{k}: missing" for k in schema.get("required", []) if k not in value]
        if schema.get("additionalProperties") is False:
            errors += [f"{path}.{k}: not allowed" for k in value if k not in props]
        for k, sub in props.items():
            if k in value:
                errors += validate_schema(value[k], sub, f"{path}.{k}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            errors += validate_schema(item, schema["items"], f"{path}[{i}]")
    return errors


# ---------------------------------------------------------------- report
@dataclass
class Fact:
    capability: str
    param: str
    value: Any
    source: str = MEASURED
    status: str = "measured"  # measured | documented | unknown | failed | skipped
    note: str = ""


@dataclass
class Report:
    name: str
    facts: list[Fact] = field(default_factory=list)
    decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    secret: str = field(default="", repr=False)

    def fact(self, capability: str, param: str, value: Any, *, source: str = MEASURED, status: str = "measured",
             note: str = "") -> None:
        self.facts.append(Fact(capability, param, value, source, status, note))

    def documented(self, capability: str, param: str, value: Any, source: str, note: str = "") -> None:
        self.fact(capability, param, value, source=source, status="documented", note=note)

    def unknown(self, capability: str, param: str, note: str) -> None:
        self.fact(capability, param, "UNKNOWN", status="unknown", note=note)

    def decide(self, key: str, verdict: str, rule: str, evidence: Any) -> None:
        self.decisions[key] = {"verdict": verdict, "rule": rule, "evidence": evidence}

    @contextlib.contextmanager
    def step(self, name: str) -> Iterator[None]:
        """Run one measurement; record a failure and carry on (a network block aborts the whole spike)."""
        t0 = now_ms()
        try:
            yield
        except NetworkBlocked:
            raise
        except Exception as exc:  # noqa: BLE001 - a spike step must never stop the others
            self.errors.append({"step": name, "error": self.redact(f"{type(exc).__name__}: {exc}"),
                                "trace": self.redact(traceback.format_exc(limit=4))})
            self.fact(name, "-", self.redact(f"{type(exc).__name__}: {short(str(exc), 200)}"), status="failed")
        finally:
            self.raw.setdefault("_step_ms", {})[name] = round(now_ms() - t0, 1)

    def redact(self, text: str) -> str:
        return text.replace(self.secret, "***") if self.secret else text

    def save(self) -> Path:
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / f"{self.name}.json"
        payload = {"name": self.name, "started_at": self.started_at, "facts": [asdict(f) for f in self.facts],
                   "decisions": self.decisions, "errors": self.errors, "raw": self.raw}
        path.write_text(self.redact(json.dumps(payload, ensure_ascii=False, indent=2, default=str)), encoding="utf-8")
        return path

    def print(self) -> None:
        print(f"\n== {self.name} ==")
        for f in self.facts:
            print(f"  [{f.status:10}] {f.capability:38} {f.param:34} {short(f.value, 110)}")
        for key, d in self.decisions.items():
            print(f"  DECISION {key}: {d['verdict']}  ({d['rule']})")
        for e in self.errors:
            print(f"  ERROR {e['step']}: {short(e['error'], 160)}")


SpikeFn = Callable[[Config, Report, argparse.Namespace], Awaitable[None]]


async def execute(name: str, run: SpikeFn, args: argparse.Namespace, cfg: Config | None = None) -> Report:
    report = Report(name)
    try:
        cfg = cfg or load_config(require_key=not getattr(args, "dry_run", False))
        report.secret = cfg.api_key
        await run(cfg, report, args)
    except Exception as exc:  # noqa: BLE001
        report.errors.append({"step": "spike", "error": report.redact(f"{type(exc).__name__}: {exc}"),
                              "trace": report.redact(traceback.format_exc(limit=6))})
    report.save()
    return report


def cli(name: str, run: SpikeFn, add_args: Callable[[argparse.ArgumentParser], None] | None = None) -> None:
    parser = argparse.ArgumentParser(prog=f"python -m spikes.{name}")
    if add_args:
        add_args(parser)
    report = asyncio.run(execute(name, run, parser.parse_args()))
    report.print()
    print(f"\nwrote {OUT / (name + '.json')}")
    sys.exit(1 if report.errors else 0)


def default_args(add_args: Callable[[argparse.ArgumentParser], None] | None, **overrides: Any) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    if add_args:
        add_args(parser)
    args = parser.parse_args([])
    for key, value in overrides.items():
        if value is not None and hasattr(args, key):
            setattr(args, key, value)
    return args
