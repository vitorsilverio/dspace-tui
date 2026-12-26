import asyncio
import threading

import httpx
import pytest

from dspace_tui import connection
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import complete
from dspace_tui.connection import connect
from dspace_tui.connection import none_failed
from dspace_tui.connection import together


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


async def test_a_safe_site_does_not_lead_to_one_that_is_not(monkeypatch):
    rest = {"host": "api.example.org", "port": 443, "nameSpace": "/server"}

    async def get(browser, address):
        return httpx.Response(200, json={"rest": rest}, request=httpx.Request("GET", address))

    monkeypatch.setattr("httpx.AsyncClient.get", get)
    rest["ssl"] = False
    assert await connection._address_in_web_interface("https://example.org") is None
    rest["ssl"] = True
    assert await connection._address_in_web_interface("https://example.org") == "https://api.example.org/server"


async def test_a_few_at_the_same_time():
    now, most = 0, 0

    async def work(number):
        nonlocal now, most
        now, most = now + 1, max(most, now + 1)
        await asyncio.sleep(0.01)
        now -= 1
        return 1 / number

    answers = await together(work, range(20))
    assert most == connection.AT_ONCE
    assert isinstance(answers[0], ZeroDivisionError)
    assert answers[1:3] == [1, 0.5]
    with pytest.raises(ZeroDivisionError):
        none_failed(answers)


async def test_nothing_waits_for_a_thread():
    release = threading.Event()
    loop = asyncio.get_running_loop()
    loop.set_default_executor(connection.Threads())
    assert await asyncio.to_thread(lambda: threading.current_thread().daemon)
    with pytest.raises(ZeroDivisionError):
        await asyncio.to_thread(lambda: 1 / 0)
    waiting = asyncio.create_task(asyncio.to_thread(release.wait))
    await asyncio.sleep(0.01)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    # It would wait for the thread, if it was one of the others
    await asyncio.wait_for(loop.shutdown_default_executor(), 1)
    release.set()
