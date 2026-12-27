import asyncio
import threading
from datetime import UTC
from datetime import datetime

import httpx
import pytest
from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceError
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation

from dspace_tui import connection
from dspace_tui.connection import Client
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


ITEM = {"uuid": "1", "type": "item", "inArchive": True, "discoverable": True, "withdrawn": False}


class Answers:
    """What a server says to each request, without one."""

    def __init__(self, monkeypatch, projection: int = 200, places=(0, 1)):
        self.asked: list[tuple[str, str, dict]] = []
        self.projection = projection
        self.places = places
        self.levels: dict[int, int] = {}
        # The changes, as they came
        self.sent: list[dict] = []
        monkeypatch.setattr(AsyncDSpaceClient, "_request", self.request)

    async def request(self, method, path, **options):
        params = options.get("params") or {}
        self.asked.append((method, path, params))
        if "projection" in params and self.projection != 200:
            error = {"status": self.projection, "error": "Error", "message": "", "path": path}
            raise DSpaceApiError(DSpaceError(timestamp=datetime.now(UTC), **error))
        self.sent += options.get("json") or []
        values = [
            {"value": str(place), "place": place, "securityLevel": self.levels.get(place)} for place in self.places
        ]
        return httpx.Response(200, json={**ITEM, "metadata": {"dc.title": values}})

    def changes(self) -> int:
        return sum(method == "PATCH" for method, _, _ in self.asked)


def replacing(place: int | str = 0) -> MetadataPatch:
    return MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/dc.title/{place}", value=Metadata(value="New"))


async def test_asks_for_every_language(monkeypatch):
    answers = Answers(monkeypatch)
    client = Client("http://localhost/server")
    await client.get_item("1")
    assert client.knows_all and len(answers.asked) == 2
    assert answers.asked[-1] == ("GET", "api/core/items/1", {"projection": "allLanguages"})
    await client._request("GET", "http://localhost/server/api/core/items?page=1&size=2")
    assert answers.asked[-1][1:] == ("http://localhost/server/api/core/items?page=1&size=2&projection=allLanguages", {})
    # It has no metadata
    await client._request("GET", "api/authn/status")
    assert answers.asked[-1] == ("GET", "api/authn/status", {})


async def test_a_server_that_hides_no_language(monkeypatch):
    answers = Answers(monkeypatch, projection=400, places=(1, 3))
    client = Client("http://localhost/server")
    await client.update_item_metadata("1", [replacing()])
    assert client.knows_all is False
    assert answers.asked[-1] == ("PATCH", "api/core/items/1", {})


async def test_changes_nothing_when_it_does_not_know_whether_something_is_hidden(monkeypatch):
    answers = Answers(monkeypatch, projection=401)
    client = Client("http://localhost/server")
    with pytest.raises(ServerProblem, match="nothing was changed"):
        await client.update_item_metadata("1", [replacing()])
    assert not answers.changes()
    # After the login it says so
    answers.projection = 200
    await client.update_item_metadata("1", [replacing()])
    assert answers.changes() == 1


@pytest.mark.parametrize("places", [(0, 2), (1,), (0, 0)])
async def test_changes_nothing_with_hidden_values(monkeypatch, places):
    answers = Answers(monkeypatch, places=places)
    client = Client("http://localhost/server")
    remove = MetadataPatch(op=PatchOperation.REMOVE, path="/metadata/dc.title/0")
    move = MetadataPatch(op=PatchOperation.MOVE, path="/metadata/dc.other/0", from_field="/metadata/dc.title/1")
    for patch in (replacing(), remove, move):
        with pytest.raises(ServerProblem, match="hides some values of dc.title"):
            await client.update_item_metadata("1", [patch])
    assert not answers.changes()
    # Adding one at the end is safe, and so are the other fields
    add = MetadataPatch(op=PatchOperation.ADD, path="/metadata/dc.title/-", value=Metadata(value="New"))
    await client.update_item_metadata("1", [add])
    client.sees_all_levels = True
    await client.update_item_metadata("1", [replacing()])
    assert answers.changes() == 2


@pytest.mark.parametrize(
    ("patches", "sent"),
    [
        ([("replace", "1", "New")], [("New", 2)]),
        ([("remove", "0", None), ("replace", "0", "New")], [None, ("New", 2)]),
        ([("add", "-", "Other"), ("replace", "0", "New")], [("Other", None), ("New", None)]),
        ([("add", "0", "Other"), ("replace", "2", "New")], [("Other", None), ("New", 2)]),
        ([("move", "0", "1"), ("replace", "0", "New")], [None, ("New", 2)]),
        ([("replace", "7", "New")], [("New", None)]),
    ],
)
async def test_says_the_level_of_the_value_that_changes(monkeypatch, patches, sent):
    answers = Answers(monkeypatch)
    answers.levels = {1: 2}
    client = Client("http://localhost/server")
    made = []
    for op, place, what in patches:
        path = f"/metadata/dc.title/{place}"
        if op == "move":
            made.append(MetadataPatch(op=op, path=path, from_field=f"/metadata/dc.title/{what}"))
        else:
            made.append(MetadataPatch(op=op, path=path, value=Metadata(value=what) if what else None))
    await client.update_item_metadata("1", made)
    values = [one.get("value") for one in answers.sent]
    assert [value and (value["value"], value.get("securityLevel")) for value in values] == sent


async def test_a_field_that_is_sent_whole_keeps_the_levels(monkeypatch):
    answers = Answers(monkeypatch, places=(0, 1, 2))
    answers.levels = {1: 2, 2: 1}
    client = Client("http://localhost/server")
    # The first one went away, and the last one has another text
    new = [Metadata(value="1"), Metadata(value="0"), Metadata(value="Other")]
    await client.update_item_metadata("1", [MetadataPatch(op="replace", path="/metadata/dc.title", value=new)])
    assert [one.get("securityLevel") for one in answers.sent[0]["value"]] == [2, None, 1]
