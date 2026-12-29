"""Separate worker process: `python -m app.workers.task_worker [--dispatch]` (BITEME_INPROC_WORKER=0 in the API).
MERGE: pass the same services as the API (`build_runtime(services=...)`)."""
from __future__ import annotations

import argparse
import signal
import threading

from app.api.v3.runtime import build_runtime


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dispatch", action="store_true", help="also run the outbox dispatcher loop")
    args = ap.parse_args()
    from app.core.obs import configure_logging
    configure_logging()                       # B9: JSON lines with task/step ids (BITEME_LOG_FORMAT=text for dev)
    rt = build_runtime()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    if args.dispatch:
        from app.services.outbox.dispatcher import run_dispatch_cycle

        def loop():
            while not stop.wait(rt.settings.dispatch_interval_seconds):
                run_dispatch_cycle(rt.factory, rt.senders, services=rt.services)
        threading.Thread(target=loop, daemon=True).start()
    rt.runner.run_forever(stop, rt.settings.worker_poll_seconds)
    sink = rt.services.get("usage_sink")
    if sink is not None:
        sink.stop()


if __name__ == "__main__":
    main()
