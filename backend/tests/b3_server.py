"""Real API process for the kill/restart acceptance test: `python -m tests.b3_server <port>`.
Env: DATABASE_URL, BITEME_ENV=test, B3_READER_LOG, B3_SLOW_PAGE, B3_SLOW_SECONDS, lease/heartbeat settings."""
import os
import sys

import uvicorn

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from tests.b3_support import FakeResolver, FileLogReader

if __name__ == "__main__":
    reader = FileLogReader(os.environ["B3_READER_LOG"], os.environ.get("B3_SLOW_PAGE"),
                           float(os.environ.get("B3_SLOW_SECONDS", "0")))
    rt = build_runtime(services={"resolver_factory": FakeResolver, "menu_reader": reader})
    uvicorn.run(create_app(rt), host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
