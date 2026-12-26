import asyncio
import threading

import pytest

from dspace_tui import connection
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import complete
from dspace_tui.connection import connect


@pytest.mark.parametrize(
    "typed, address",
    [
        (" demo.dspace.org/server/ ", "https://demo.dspace.org/server"),
        ("localhost:8080/server", "http://localhost:8080/server"),
        ("http://example.org/server/api", "http://example.org/server"),
    ],
)
def test_completes_an_address(typed, address):
    assert complete(typed) == address


async def test_finds_the_api_from_the_site(server):
    client, address = await connect(server.url.removesuffix("/server"))
    assert address == server.url
    assert client.api_info.dspaceName == "Test repository"


async def test_finds_the_api_from_the_web_interface(server):
    host, port = server.url.removeprefix("http://").removesuffix("/rest").removesuffix("/server").split(":")
    rest = {"ssl": False, "host": host, "port": int(port), "nameSpace": "/server"}
    server.replies["/ui/assets/config.json"] = (200, {"rest": rest})
    _, address = await connect(f"http://{host}:{port}/ui")
    assert address == server.url


@pytest.mark.parametrize("rest", [None, [], {}, {"ssl": False, "host": "x", "port": "y", "nameSpace": "/"}])
async def test_a_web_interface_that_does_not_say_where_the_api_is(server, rest):
    server.replies["/ui/assets/config.json"] = (200, {"rest": rest})
    with pytest.raises(ServerProblem, match="no DSpace"):
        await connect(f"{server.url.removesuffix('/server')}/ui")


def test_a_safe_site_does_not_lead_to_one_that_is_not(monkeypatch):
    class Answer:
        def raise_for_status(self):
            return self

        def json(self):
            return {"rest": {"ssl": self.ssl, "host": "api.example.org", "port": 443, "nameSpace": "/server"}}

    monkeypatch.setattr(connection.httpx, "get", lambda *args, **kwargs: Answer())
    Answer.ssl = False
    assert connection._address_in_web_interface("https://example.org") is None
    Answer.ssl = True
    assert connection._address_in_web_interface("https://example.org") == "https://api.example.org/server"


async def test_an_error_in_the_background_comes_back():
    with pytest.raises(ZeroDivisionError):
        await connection.in_background(lambda: 1 / 0)


async def test_an_answer_that_nobody_waits_for_is_dropped():
    release = threading.Event()
    task = asyncio.create_task(connection.in_background(release.wait))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.sleep(0.05)
