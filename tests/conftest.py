"""A small DSpace server in memory, so that the tests run offline with the real dspace-client."""

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from typing import Any

import pytest


@dataclass
class FakeDSpace:
    url: str = ""
    # What each path answers: a status and a body, which is JSON unless it is bytes
    replies: dict[str, tuple[int, Any]] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)


@pytest.fixture
def server() -> Iterator[FakeDSpace]:
    fake = FakeDSpace()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            fake.requests.append(self.path)
            status, body = fake.replies.get(path, (404, b"Not found"))
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("DSPACE-XSRF-TOKEN", "csrf")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{http.server_port}/server"
    fake.replies["/server/api"] = (
        200,
        {
            "dspaceUI": "http://localhost:4000",
            "dspaceName": "Test repository",
            "dspaceServer": fake.url,
            "dspaceVersion": "DSpace 10.2",
            "type": "root",
            "_links": {"self": {"href": f"{fake.url}/api"}},
        },
    )
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield fake
    http.shutdown()
    http.server_close()
