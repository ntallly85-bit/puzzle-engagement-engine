from __future__ import annotations

import pytest

from engagement_engine.config import EngagementConfig
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import EngagementPlan, PlannerOptions
from engagement_engine.planner import EngagementPlanner
from engagement_engine.samples import SAMPLE_PUZZLE


@pytest.fixture
def config() -> EngagementConfig:
    return EngagementConfig()


@pytest.fixture
def puzzle():
    return SAMPLE_PUZZLE.model_copy(deep=True)


@pytest.fixture
def memory() -> InMemoryChannelMemory:
    return InMemoryChannelMemory()


@pytest.fixture
def planner(config, memory) -> EngagementPlanner:
    return EngagementPlanner(
        config=config,
        memory=memory,
        id_factory=lambda: "plan-test",
    )


@pytest.fixture
def plan(planner, puzzle) -> EngagementPlan:
    return planner.plan(
        puzzle,
        PlannerOptions(include_extra_puzzle=True, include_debate=True),
    )


@pytest.fixture
def live_http_server():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Server:
        def __init__(self):
            self.routes = {}
            self.requests = []
            outer = self

            class Handler(BaseHTTPRequestHandler):
                def _handle(self):
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    body = self.rfile.read(length) if length else b""
                    path = self.path.split("?", 1)[0]
                    outer.requests.append(
                        {
                            "method": self.command,
                            "path": self.path,
                            "body": body,
                            "headers": dict(self.headers.items()),
                        }
                    )
                    route = outer.routes.get((self.command, path))
                    if route is None:
                        route = outer.routes.get((self.command, "*"))
                    if route is None:
                        self.send_response(404)
                        self.end_headers()
                        self.wfile.write(b'{"error":"not found"}')
                        return
                    result = route(self) if callable(route) else route
                    status, headers, payload = result
                    if isinstance(payload, (dict, list)):
                        payload = json.dumps(payload, ensure_ascii=False).encode()
                    elif isinstance(payload, str):
                        payload = payload.encode()
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

                do_GET = _handle
                do_POST = _handle
                do_PUT = _handle
                do_DELETE = _handle

                def log_message(self, *args):
                    return

            self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self.thread.start()
            self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

        def stop(self):
            self.httpd.shutdown()
            self.httpd.server_close()
            self.thread.join(timeout=2)

    server = Server()
    yield server
    server.stop()
