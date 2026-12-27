"""A small DSpace server in memory, so that the tests run offline with the real dspace-client.

Its answers have the shape of the ones of a real DSpace 10.
"""

import json
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import urlsplit

import browsing
import entities
import jwt
import pytest
from administering import Administering
from depositing import Depositing
from integrating import Integrating
from linking import Linking
from managing import TOP
from managing import Managing
from queuing import Queue
from reading import Reading
from running import Running

from dspace_tui.app import DSpaceTui

ERROR = {"timestamp": "2026-01-01T00:00:00Z", "status": 401, "error": "Unauthorized", "message": "No", "path": "/"}


def dso(kind: str, uuid: str, handle: int, metadata: dict[str, list[str]], **properties) -> dict:
    return {
        "id": uuid,
        "uuid": uuid,
        "name": metadata["dc.title"][0],
        "handle": f"123456789/{handle}",
        "metadata": {
            name: [
                {"value": value, "language": None, "authority": None, "confidence": -1, "place": place}
                for place, value in enumerate(values)
            ]
            for name, values in metadata.items()
        },
        "type": kind,
        "_links": {"self": {"href": f"http://localhost/server/api/core/{kind}s/{uuid}"}},
        **properties,
    }


def an_item(number: int, **metadata: list[str]) -> dict:
    fields = {
        "dc.title": [f"Item number {number:02}"],
        "dc.contributor.author": ["Doe, Jane"] if number % 2 else ["Roe, Richard", "Doe, Jane"],
        "dc.date.issued": [f"{2000 + number}-01"],
        "dc.date.accessioned": [f"2026-01-{number:02}T10:00:00Z"],
        "dc.type": ["Thesis"],
        "dc.description.abstract": [f"What item {number} is about."],
        "dc.identifier.uri": [f"https://repository.example.org/handle/123456789/{number}"],
    }
    fields |= {name.replace("_", "."): values for name, values in metadata.items()}
    return dso(
        "item", f"item-{number}", number, fields, inArchive=True, discoverable=True, withdrawn=False, entityType=None
    )


@dataclass
class FakeDSpace:
    url: str = ""
    # What a path answers: a status and a body, which is JSON unless it is bytes. A function gets the query
    replies: dict[str, tuple[int, Any]] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)
    # The paths that only answer to who is logged in
    private: set[str] = field(default_factory=set)
    # The paths where every change fails
    broken: set[str] = field(default_factory=set)
    items: list[dict] = field(default_factory=lambda: [an_item(number) for number in range(1, 26)])
    # The items of each collection
    inside: dict[str, list[str]] = field(default_factory=lambda: {"collection-1": ["item-1", "item-2"]})
    login_methods: str = 'password realm="DSpace REST API"'
    # What the user may do in the whole site
    may: set[str] = field(default_factory=lambda: {"administratorOf", "canSubmit"})
    # What others may do, by the id of each
    others: dict[str, set[str]] = field(default_factory=dict)
    # What was asked in the name of someone else, and by whoever is logged in: the method, the path and who
    behalf: list[tuple[str, str, str | None]] = field(default_factory=list)
    # The tokens that still work
    tokens: set[str] = field(default_factory=set)
    token_lifetime: int = 1800
    depositing: Depositing = field(default_factory=Depositing)
    managing: Managing = field(default_factory=Managing)
    administering: Administering = field(default_factory=Administering)
    running: Running = field(default_factory=Running)
    integrating: Integrating = field(default_factory=Integrating)
    queue: Queue = field(default_factory=Queue)
    linking: Linking = field(default_factory=Linking)
    reading: Reading = field(default_factory=Reading)
    # Lets a test see the app while the server is still thinking
    ready: threading.Event = field(default_factory=threading.Event)

    def search(self, query: dict[str, list[str]]) -> dict:
        found = list(self.items)
        if query.get("configuration") == ["workspace"]:
            return self.page_of([*self.depositing.mine(), *found[:1]], query, [])
        if query.get("configuration") == ["supervisedWorkspace"]:
            return self.page_of(self.depositing.followed, query, [])
        if query.get("configuration") == ["supervision"]:
            waiting, facets = self.queue.search(query)
            return self.page_of(waiting, query, facets)
        if query.get("configuration") == ["administrativeView"]:
            return self.page_of(self.all_with(query), query, [])
        if "community" in query.get("dsoType", []):
            places = self.replies["/server/api/core/communities"][1]["_embedded"]["communities"]
            places = places + self.replies["/server/api/core/collections"][1]["_embedded"]["collections"]
            found = places + (found if "item" in query["dsoType"] else [])
        words = query.get("query")
        if words and ("relation." in words[0] or "search." in words[0]):
            found = [item for item in found if entities.matches(item, words[0])]
        elif words:
            found = [item for item in found if words[0].lower() in item["name"].lower()]
        if scope := query.get("scope"):
            found = [item for item in found if item["uuid"] in self.inside.get(scope[0], [])]
        for value in query.get("f.author", []):
            found = [item for item in found if value.removesuffix(",equals") in self.authors(item)]
        for value in query.get("f.title", []):
            text, _, operator = value.rpartition(",")
            found = [item for item in found if (text in item["name"]) == (operator == "contains")]
        name, order = query.get("sort", ["dc.title,asc"])[0].split(",")
        if name != "score":
            found.sort(
                key=lambda item: item["metadata"].get(name, [{"value": ""}])[0]["value"],
                reverse=order.lower() == "desc",
            )
        return self.page_of(found, query, self.facets([one for one in found if one["type"] == "item"]))

    def all_with(self, query: dict[str, list[str]]) -> list[dict]:
        """The items that have, or don't have, the fields in the words of a search. The order is the one they are in."""
        [words] = query["query"]
        found = self.items
        if "withdrawn:true OR" in words:
            text = words.rpartition(" AND (")[2].rstrip(")").lower() if " AND " in words else ""
            hidden = [item for item in found if item["withdrawn"] or not item["discoverable"]]
            return [item for item in hidden if text in item["name"].lower()]
        if scope := query.get("scope"):
            found = [item for item in found if item["uuid"] in self.inside.get(scope[0], [])]
        for sign, name in re.findall(r"(-?)([\w.]+):\[\* TO \*\]", words):
            found = [item for item in found if (name in item["metadata"]) != bool(sign)]
        if "dateIssued" in words:
            dates = {item["uuid"]: item["metadata"]["dc.date.issued"][0]["value"] for item in found}
            found = [item for item in found if not re.match(r"(1[5-9]|20)\d\d", dates[item["uuid"]])]
        return found

    @staticmethod
    def configuration(query: dict[str, list[str]]) -> dict:
        """The filters and orders for a kind of item. The unknown ones have the ones for everything."""
        if query.get("configuration") == ["person"]:
            filters, orders = ["jobTitle"], ["score", "person.familyName", "dc.date.accessioned"]
        elif query.get("configuration") == ["supervision"]:
            filters, orders = ["namedresourcetype", "submitter"], ["score", "dc.title"]
        else:
            filters = ["title", "author", "subject", "dateIssued", "entityType"]
            orders = ["score", "dc.title"]
        return {
            "filters": [
                {"filter": name, "operators": [{"operator": one} for one in ("equals", "contains", "notcontains")]}
                for name in filters
            ],
            "sortOptions": [{"name": name, "sortOrder": "desc" if name == "score" else "asc"} for name in orders],
        }

    @staticmethod
    def page_of(found: list[dict], query: dict[str, list[str]], facets: list[dict]) -> dict:
        size, page = int(query.get("size", ["20"])[0]), int(query.get("page", ["0"])[0])
        hits = [{"hitHighlights": None, "_embedded": {"indexableObject": item}} for item in found]
        results = {
            "_embedded": {"objects": hits[page * size : (page + 1) * size]},
            "page": paged(len(hits), page, size),
            "_links": {},
        }
        return {"_embedded": {"searchResult": results, "facets": facets}, "_links": {}}

    @staticmethod
    def authors(item: dict) -> list[str]:
        return [value["value"] for value in item["metadata"].get("dc.contributor.author", [])]

    def facets(self, items: list[dict]) -> list[dict]:
        authors = Counter(author for item in items for author in self.authors(item))
        metadata = [item["metadata"] for item in items]
        dates = [some["dc.date.issued"][0]["value"] for some in metadata if "dc.date.issued" in some]
        dates = [date for date in dates if date[:4].isdigit()]
        decades = Counter(f"{date[:3]}0" for date in dates)
        kinds = Counter(item["entityType"] for item in items if item["entityType"])
        found = {kind: (count, f"{kind},equals") for kind, count in kinds.most_common()}
        return [
            *([self.facet("entityType", found)] if found else []),
            self.facet("author", {name: (count, f"{name},equals") for name, count in authors.most_common()}, more=True),
            self.facet(
                "dateIssued",
                {
                    f"{start} - {int(start) + 9}": (count, f"[{start} TO {int(start) + 9}],equals")
                    for start, count in decades.items()
                },
            ),
            self.facet("subject", {}),
        ]

    @staticmethod
    def facet(name: str, values: dict[str, tuple[int, str]], more: bool = False) -> dict:
        return {
            "name": name,
            "facetType": "text",
            "_links": {"next": {"href": "http://localhost/next"}} if more else {},
            "_embedded": {
                "values": [
                    {
                        "label": label,
                        "count": count,
                        "_links": {"search": {"href": f"http://localhost/search?f.{name}={quote(wanted)}"}},
                    }
                    for label, (count, wanted) in values.items()
                ]
            },
        }


def paged(total: int, number: int = 0, size: int = 20) -> dict:
    return {"number": number, "size": size, "totalPages": -(-total // size), "totalElements": total}


def a_list(name: str, objects: list[dict]) -> dict:
    return {"_embedded": {name: objects}, "_links": {}, "page": paged(len(objects))}


@pytest.fixture
def server() -> Iterator[FakeDSpace]:
    fake = FakeDSpace()
    fake.linking.find = lambda path: fake.managing.objects.get(path) or fake.replies[f"/server/api/{path}"][1]
    fake.linking.submit = lambda: fake.depositing.with_errors(fake.depositing.add(100))
    fake.ready.set()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        @property
        def logged_in(self) -> bool:
            return (self.headers.get("Authorization") or "").removeprefix("Bearer ") in fake.tokens

        def do_POST(self):
            fake.requests.append(self.path)
            if "/authn/" not in self.path:
                self.change("POST")
                return
            sent = parse_qs(self.body().decode())
            if self.path.endswith("/logout"):
                fake.tokens.clear()
                self.answer(204, b"")
            elif sent.get("user") == ["jane@example.org"] and sent.get("password") == ["secret"]:
                token = jwt.encode({"exp": int(time.time()) + fake.token_lifetime, "n": len(fake.requests)}, "k" * 32)
                fake.tokens.add(token)
                self.answer(200, b"", {"Authorization": f"Bearer {token}"})
            else:
                self.answer(401, b"")

        def do_PATCH(self):
            fake.requests.append(self.path)
            self.change("PATCH")

        def do_PUT(self):
            fake.requests.append(self.path)
            self.change("PUT")

        def do_DELETE(self):
            fake.requests.append(self.path)
            self.change("DELETE")

        def body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def change(self, method: str) -> None:
            body = self.body()
            path, _, query = self.path.partition("?")
            fake.behalf.append((method, path, self.headers.get("X-On-Behalf-Of")))
            fake.ready.wait(5)
            if not self.logged_in and not path.startswith("/server/api/tools/"):
                self.answer(401, ERROR)
            elif path in fake.broken:
                self.answer(500, {**ERROR, "status": 500, "error": "Broken", "message": "It broke"})
            else:
                what = (method, path, parse_qs(query), body)
                fake.queue.acting_as = self.headers.get("X-On-Behalf-Of")
                parts = (
                    *(fake.queue, fake.reading, fake.linking, fake.integrating, fake.running),
                    *(fake.administering, fake.depositing, fake.managing),
                )
                self.answer(*next(filter(None, (part.answer(*what) for part in parts)), (404, b"")))

        def do_GET(self):
            path, _, query = self.path.partition("?")
            fake.requests.append(self.path)
            someone = self.headers.get("X-On-Behalf-Of")
            fake.behalf.append(("GET", path, someone))
            if path == "/server/api/authn/status":
                links = {"eperson": {"href": f"{fake.url}/api/eperson/epersons/{someone or 'jane'}"}}
                body = {"authenticated": self.logged_in, "authenticationMethod": None, "_links": links}
                self.answer(200, body, {"WWW-Authenticate": fake.login_methods})
                return
            if path in fake.private and not self.logged_in:
                self.answer(401, ERROR)
                return
            if path != "/server/api":
                fake.ready.wait(5)
            status, body, *headers = (
                fake.queue.answer("GET", path, parse_qs(query), b"")
                or fake.reading.answer("GET", path, parse_qs(query), b"")
                or fake.linking.answer("GET", path, parse_qs(query), b"")
                or fake.integrating.answer("GET", path, parse_qs(query), b"")
                or fake.running.answer("GET", path, parse_qs(query), b"")
                or fake.administering.answer("GET", path, parse_qs(query), b"")
                or fake.depositing.answer("GET", path, parse_qs(query), b"")
                or fake.managing.answer("GET", path, parse_qs(query), b"")
                or browsing.answer(fake.items, path, parse_qs(query))
                or fake.replies.get(path)
                or (404, b"Not found")
            )
            if isinstance(body, Callable):
                body = body(parse_qs(query))
            self.answer(status, body, *headers)

        def answer(self, status, body, headers=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("DSPACE-XSRF-TOKEN", "csrf")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{http.server_port}/server"
    community = dso("community", "community-1", 101, {"dc.title": ["Theses"]}, archivedItemsCount=2)
    empty = dso("community", "community-2", 102, {"dc.title": ["Archive"]}, archivedItemsCount=-1)
    collection = dso("collection", "collection-1", 103, {"dc.title": ["[red]Physics"]}, archivedItemsCount=2)
    core, discover = "/server/api/core", "/server/api/discover"
    vocabulary = {"id": "types", "name": "types", "scrollable": True, "hierarchical": False}
    types = [
        {"display": name, "value": name, "otherInformation": {}, "type": "vocabularyEntry"}
        for name in ("Article", "Book", "Thesis")
    ]
    subject = {"display": "Optics", "value": "Physics::Optics", "authority": "optics-1"}
    subject |= {"otherInformation": {"parent": "Physics"}, "type": "vocabularyEntry"}
    fake.replies = {
        "/server/api": (
            200,
            {
                "dspaceUI": "https://repository.example.org",
                "dspaceName": "Test repository",
                "dspaceServer": fake.url,
                "dspaceVersion": "DSpace 10.2",
                "type": "root",
                "_links": {"self": {"href": f"{fake.url}/api"}},
            },
        ),
        f"{discover}/search/objects": (200, fake.search),
        f"{discover}/search/facets": (200, lambda query: {"_embedded": {"facets": fake.facets(fake.items)}}),
        f"{discover}/facets/author": (
            200,
            lambda query: fake.facet("author", {f"Author {n}": (1, f"Author {n},equals") for n in range(30)}),
        ),
        f"{discover}/search": (200, fake.configuration),
        f"{core}/communities": (200, a_list("communities", [community, empty])),
        f"{core}/communities/search/top": (200, a_list("communities", [community, empty])),
        f"{core}/communities/community-1/subcommunities": (200, a_list("subcommunities", [])),
        f"{core}/communities/community-1/collections": (200, a_list("collections", [collection])),
        f"{core}/communities/community-2/subcommunities": (200, a_list("subcommunities", [])),
        f"{core}/communities/community-2/collections": (200, a_list("collections", [])),
        f"{core}/sites": (200, a_list("sites", [dso("site", "site-1", 0, {"dc.title": ["Test repository"]})])),
        "/server/api/authz/authorizations/search/object": (
            200,
            lambda query: a_list(
                "authorizations",
                [
                    {"id": name}
                    for name in query["feature"]
                    if name in fake.others.get(query.get("eperson", [""])[0], fake.may)
                ],
            ),
        ),
        "/server/api/eperson/epersons/jane": (
            200,
            dso(
                "eperson",
                "jane",
                0,
                {"dc.title": ["Jane Doe"]},
                canLogIn=True,
                email="jane@example.org",
                requireCertificate=False,
            ),
        ),
        "/server/api/eperson/epersons/jane/groups": (
            200,
            a_list("groups", [dso("group", "group-1", 0, {"dc.title": ["Librarians"]}, permanent=False)]),
        ),
        f"{core}/collections/collection-1": (200, collection),
        f"{core}/collections/collection-1/parentCommunity": (200, community),
        f"{core}/communities/community-1/parentCommunity": (204, b""),
        f"{core}/communities/community-2/parentCommunity": (204, b""),
        f"{core}/collections/search/findSubmitAuthorized": (
            200,
            lambda query: a_list("collections", [collection] if "zzz" not in str(query) else []),
        ),
        "/server/api/submission/vocabularies/types": (200, vocabulary),
        "/server/api/submission/vocabularies/types/entries": (200, a_list("entries", types)),
        "/server/api/submission/vocabularies/subjects/entries": (200, a_list("entries", [subject])),
        f"{core}/collections": (200, a_list("collections", [collection])),
        f"{core}/items/item-25": (200, an_item(25)),
        f"{core}/items/item-25/owningCollection": (200, collection),
        f"{core}/items/item-25/accessStatus": (200, {"status": "open.access", "embargoDate": None}),
        f"{core}/items/item-25/bundles": (
            200,
            a_list("bundles", [dso("bundle", name, 0, {"dc.title": [name]}) for name in ("ORIGINAL", "LICENSE")]),
        ),
        f"{core}/bundles/ORIGINAL/bitstreams": (
            200,
            a_list("bitstreams", [dso("bitstream", "file-1", 0, {"dc.title": ["thesis.pdf"]}, sizeBytes=1500)]),
        ),
        f"{core}/bitstreams/file-1/content": (200, b"x" * 1500),
    }
    threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
    yield fake
    fake.ready.set()
    http.shutdown()
    http.server_close()


@pytest.fixture
def managed(server) -> Managing:
    """The simulated server for someone who may do everything with the content."""
    managing = server.managing

    def the(path: str) -> Any:
        return server.replies[f"/server/api/{path}"][1]

    managing.may = {
        *("canCreateCommunities", "canCreateCollections", "canEditMetadata", "canManagePolicies", "canDelete"),
        *("canManageBitstreamBundles", "canMakePrivate", "canMakeDiscoverable", "canMove", "withdrawItem"),
    }
    [community, empty] = the(TOP)["_embedded"]["communities"]
    [collection] = the("core/collections")["_embedded"]["collections"]
    drafts = dso("collection", "collection-2", 104, {"dc.title": ["Drafts"]}, archivedItemsCount=0)
    for one in (community, empty):
        managing.put(f"core/communities/{one['uuid']}", one, TOP)
        managing.lists[f"core/communities/{one['uuid']}/subcommunities"] = []
        managing.lists[f"core/communities/{one['uuid']}/collections"] = []
    for one in (collection, drafts):
        managing.put(f"core/collections/{one['uuid']}", one, "core/communities/community-1/collections")
    managing.lists["core/collections/search/findSubmitAuthorized"] = [collection, drafts]
    item = managing.put("core/items/item-25", server.items[24])
    managing.collection_of["item-25"] = "collection-1"
    bundles = "core/items/item-25/bundles"
    for bundle in the(bundles)["_embedded"]["bundles"]:
        managing.put(f"core/bundles/{bundle['uuid']}", bundle, bundles)
        managing.lists[f"core/bundles/{bundle['uuid']}/bitstreams"] = []
    [file] = the("core/bundles/ORIGINAL/bitstreams")["_embedded"]["bitstreams"]
    other = dso("bitstream", "file-2", 0, {"dc.title": ["data.csv"]}, sizeBytes=20)
    for one in (file, other):
        managing.put(f"core/bitstreams/{one['uuid']}", one, "core/bundles/ORIGINAL/bitstreams")
    managing.allow(item["uuid"], group="Anonymous")
    managing.allow("file-1", group="Anonymous", startDate="2030-01-31", policyType="TYPE_CUSTOM")
    return managing


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    """Keeps the settings and the downloads of the tests away from the ones of the person."""
    monkeypatch.setattr("dspace_tui.settings.user_config_path", lambda *args, **kwargs: tmp_path / "config")
    monkeypatch.setattr("dspace_tui.item.user_downloads_path", lambda: tmp_path)
    monkeypatch.setattr("dspace_tui.changes.user_data_path", lambda *args, **kwargs: tmp_path / "data")
    monkeypatch.setattr("dspace_tui.same.user_data_path", lambda *args, **kwargs: tmp_path / "data")
    return tmp_path


class Terminal:
    """The app as a person sees it: keys go in and text comes out."""

    def __init__(self, app: DSpaceTui, pilot):
        self.app = app
        self.pilot = pilot

    async def settle(self) -> None:
        """Wait until nothing is loading."""
        idle = 0
        for _ in range(1000):
            await self.pilot.pause(0.01)
            # The tree of files of Textual has one that never ends
            if not any(worker.is_running and worker.name != "_loader" for worker in self.app.workers):
                idle += 1
            else:
                idle = 0
            # What just ended can open a screen, which starts to load only after it is drawn
            if idle == 4:
                break
        else:
            raise AssertionError(f"Still working: {[worker.name for worker in self.app.workers]}")
        await self.pilot.pause()

    async def press(self, *keys: str) -> None:
        for key in keys:
            await self.pilot.press(key)
            await self.settle()

    async def type(self, text: str) -> None:
        await self.pilot.press(*({" ": "space", "\n": "enter", "\t": "tab"}.get(key, key) for key in text))

    async def point(self, selector: str, text: str) -> None:
        """Put the cursor on the line of a list that has a text, as someone does with the arrows."""
        widget = self.app.screen.query_one(selector)
        widget.focus()
        lines = [str(widget.get_option_at_index(index).prompt) for index in range(widget.option_count)]
        widget.highlighted = next(index for index, line in enumerate(lines) if text in line)
        await self.settle()

    async def click_on(self, text: str) -> None:
        """Click on the first place of the metadata that has a text."""
        details = self.app.screen.query_one("#item")
        for y, strip in enumerate(self.app.screen._compositor.render_strips()):
            x = strip.text.find(text)
            if x >= 0 and details.region.contains(x, y):
                await self.pilot.click(offset=(x + 1, y))
                await self.settle()
                return
        raise AssertionError(f"{text} is not in the metadata")

    @property
    def text(self) -> str:
        """Everything on the screen, with the lines of the boxes taken out."""
        lines = ["".join(segment.text for segment in strip) for strip in self.app.screen._compositor.render_strips()]
        return re.sub(r"[│╭╮╰╯─]", " ", "\n".join(lines))

    @property
    def notices(self) -> list[str]:
        return [notice.message for notice in self.app._notifications]


@pytest.fixture
def reader(server) -> Reading:
    """The simulated server with what it has for its readers."""
    kinds = ("communities", "collections")
    places = [server.replies[f"/server/api/core/{kind}"][1]["_embedded"][kind] for kind in kinds]
    server.reading.start(server.replies["/server/api/eperson/epersons/jane"][1], sum(places, []))
    return server.reading


@pytest.fixture
def administered(server, managed) -> Administering:
    """The simulated server for an administrator, with people, groups and registries."""
    managed.may |= {"canManageAdminGroup", "canManageSubmitterGroup", "canManageWorkflowGroup"}
    collection = managed.objects["core/collections/collection-1"]
    steps = ("reviewer", "editor", "finaleditor")
    address = f"{server.url}/api/core/collections/collection-1/workflowGroups"
    collection["_links"]["workflowGroups"] = [{"href": f"{address}/{step}"} for step in steps]
    server.administering.start(collection, managed.objects["core/communities/community-1"])
    return server.administering


@pytest.fixture
def running(server, managed, administered) -> Running:
    """The simulated server with scripts, processes and what an administrator sees of the system."""
    managed.may |= {"administratorOf"}
    server.running.start()
    return server.running


@pytest.fixture
def integrating(server, running, managed) -> Integrating:
    """The simulated server with everything that has to do with other systems, for an administrator."""
    server.may |= {"canSeeQA", "coarNotifyEnabled"}
    names = {"dc.title": ["Doe, Jane"], "person.familyName": ["Doe"], "person.givenName": ["Jane"]}
    state = {"inArchive": True, "discoverable": True, "withdrawn": False}
    server.integrating.start(dso("item", "person-1", 30, names, **state))
    return server.integrating


@pytest.fixture
def terminal():
    """Opens the app at an address, in a window of a size."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def opened(
        address: str | None, size: tuple[int, int] = (150, 45), moving: bool = False, settled: bool = True
    ):
        app = DSpaceTui(address)
        # The tests of what moves turn it on
        app.animation_level = "full" if moving else "none"
        text = ""
        try:
            async with app.run_test(size=size) as pilot:
                here = Terminal(app, pilot)
                if settled:
                    await here.settle()
                try:
                    yield here
                except BaseException:
                    text = f"{here.text}\n{here.notices}"
                    raise
        finally:
            # Textual keeps what is printed while the app runs
            print(text)

    return opened


def asked(fake: FakeDSpace, path: str) -> list[dict[str, list[str]]]:
    """The queries of the requests to a path."""
    return [parse_qs(urlsplit(request).query) for request in fake.requests if urlsplit(request).path.endswith(path)]


async def log_in(here: Terminal) -> None:
    """Without the keys, which take time. The tests of the login press them."""
    await here.app.log_in(lambda client: client.login("jane@example.org", "secret"))
    await here.app.settle()
    await here.settle()
