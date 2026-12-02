import logging
import sys
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SPEC = str(ROOT / "demo" / "openapi.yaml")
logging.getLogger("werkzeug").setLevel(logging.ERROR)


def _serve(buggy: bool):
    from demo.library_api import create_app
    srv = make_server("127.0.0.1", 0, create_app(buggy))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def clean_api():
    srv = _serve(False)
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def buggy_api():
    srv = _serve(True)
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
