"""Talking to a DSpace server without blocking the interface."""

import asyncio
import copy
import io
import re
import threading
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor
from operator import attrgetter
from pathlib import Path
from typing import Any
from typing import TypeVar
from urllib.parse import urlencode
from urllib.parse import urlsplit

import httpx
from dspace import AsyncDSpaceClient
from dspace import DSpaceAddressError
from dspace import DSpaceApiError
from dspace import DSpaceAuthenticationError
from dspace import DSpaceMetadataField
from dspace import DSpaceResponsePage
from dspace import DSpaceSessionExpiredError

T = TypeVar("T")

# Shorter than what dspace-client waits, because someone is looking at the screen
TIMEOUT = 30
AT_ONCE = 8


class ServerProblem(Exception):
    """The server could not be reached or gave no useful answer. The message is for the person to read."""


class Refused(ServerProblem):
    """The server didn't take a change of an item, because more would be wrong with it than before."""

    def __init__(self, problems: list[tuple[str, str]]):
        super().__init__("The server doesn't accept this value.")
        # The name of each problem, and its place in the form
        self.problems = problems


class LoginNeeded(ServerProblem):
    """Only people who are logged in can do this."""


class LoginEnded(LoginNeeded):
    """The login ran out, or was ended somewhere else."""


class Threads(ThreadPoolExecutor):
    """For the few things that asyncio still does in threads, such as finding a server by its name.

    These are daemons, unlike the ones of asyncio, so that leaving the app never waits for them.
    """

    def submit(self, function: Callable[..., T], /, *args: Any, **kwargs: Any) -> Future[T]:
        future: Future[T] = Future()

        def run() -> None:
            if not future.set_running_or_notify_cancel():
                return
            try:
                result = function(*args, **kwargs)
            except BaseException as error:
                future.set_exception(error)
            else:
                future.set_result(result)

        threading.Thread(target=run, daemon=True).start()
        return future


async def every(client: AsyncDSpaceClient, first: Awaitable[DSpaceResponsePage]) -> list[Any]:
    """What is in a page and in all the ones after it."""
    return [one async for one in client.iterate(await first)]


async def metadata_fields(client: AsyncDSpaceClient) -> list[DSpaceMetadataField]:
    """Every metadata field, in the order of the names."""
    return sorted(await every(client, client.get_metadata_fields(size=100)), key=attrgetter("full_name"))


async def together(function: Callable[[Any], Awaitable[T]], things: Iterable[Any]) -> list[T | Exception]:
    """Call a function with each thing, several at the same time, and wait for all.

    What goes wrong takes the place of the answer.
    """
    # A few at a time, because an item can have hundreds of files
    turn = asyncio.Semaphore(AT_ONCE)

    async def run(thing: Any) -> T:
        async with turn:
            return await function(thing)

    answers = await asyncio.gather(*(run(thing) for thing in things), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, asyncio.CancelledError):
            # Nobody waits for the answers any more
            raise answer
    return answers


def none_failed(answers: Iterable[T | Exception]) -> list[T]:
    """The answers of ``together``, when each one is needed."""
    answers = list(answers)
    for answer in answers:
        if isinstance(answer, Exception):
            raise answer
    return answers


async def ask(function: Callable[..., Awaitable[T]], *args: Any, **kwargs: Any) -> T:
    """Call a method of dspace-client. Whatever goes wrong becomes a ServerProblem."""
    try:
        return await function(*args, **kwargs)
    except ServerProblem:
        # It is a sentence for a person already
        raise
    except DSpaceSessionExpiredError as error:
        raise LoginEnded(explain(error)) from error
    except DSpaceApiError as error:
        if error.dspace_error.status == 422 and (problems := problems_in(error.dspace_error.message)):
            raise Refused(problems) from error
        # The server answers 403 and not 401 to someone who is logged in and still may not
        problem = LoginNeeded if error.dspace_error.status == 401 else ServerProblem
        raise problem(explain(error)) from error
    except Exception as error:
        raise ServerProblem(explain(error)) from error


def problems_in(message: str | None) -> list[tuple[str, str]]:
    """What the server says that would be wrong with an item, each with its place in the form."""
    # dspace-client keeps the start of the answer, so a long one is not JSON any more
    found = re.findall(r'"message": ?"(error\.validation[^"]*)", ?"paths": ?\[([^\]]*)', message or "")
    return [(name, path) for name, paths in found for path in re.findall(r'"([^"]*)"', paths)]


def explain(error: Exception) -> str:
    """Say what went wrong in a sentence for a person."""
    if isinstance(error, DSpaceSessionExpiredError):
        return "Your login ran out."
    if isinstance(error, DSpaceAuthenticationError):
        return f"{error}."
    if isinstance(error, ImportError):
        return "The login in the browser needs one more part of dspace-tui: pipx install --force dspace-tui[browser]"
    if isinstance(error, DSpaceApiError):
        match error.dspace_error.status:
            case 401:
                return "Only people who are logged in can see this. Press l to log in."
            case 403:
                return "You don't have permission for this."
            case 404:
                return "The server doesn't have this."
            case status:
                return f"The server answered {status}: {error.dspace_error.message or error.dspace_error.error}"
    if isinstance(error, httpx.TimeoutException):
        return "The server took too long to answer."
    if isinstance(error, httpx.HTTPError):
        return f"The server could not be reached: {error}"
    if isinstance(error, OSError):
        return f"The file could not be saved: {error.strerror or error}"
    return f"The server gave an answer that dspace-tui does not understand ({type(error).__name__})."


def complete(address: str) -> str:
    """Write an address in full. Without a scheme it is https, except on this computer."""
    address = address.strip().rstrip("/")
    if "://" not in address:
        host = address.split("/")[0].split(":")[0]
        address = f"{'http' if host in ('localhost', '127.0.0.1') else 'https'}://{address}"
    return address.removesuffix("/api")


class Client(AsyncDSpaceClient):
    """The client of dspace-client, which sees every value of the metadata before it changes any.

    Since DSpace 10, the server hides values: the ones in other languages, when a field has some in the language of the
    reader, and the ones with a level of security that is not for the reader. A change says the place of a value among
    all of them, so with some hidden it would go to the wrong one. A change that doesn't say the level of a value takes
    it out, and everyone would see the value, so this says the one that it had.
    """

    ALL = {"projection": "allLanguages"}
    # Where the objects with metadata are
    PLACES = re.compile(r"(?:.*/)?api/(?:core|discover|eperson|submission|versioning|workflow)/")
    # Whether the server takes the question for every language. The ones before DSpace 10 refuse it, and hide none.
    # None is when it doesn't say
    knows_all: bool | None = None
    # Whether who is logged in administers the site, so that no level of security hides anything
    sees_all_levels = False

    def __init__(self, *args: Any, **options: Any):
        super().__init__(*args, **options)
        self.was_asked = False
        self.learning = asyncio.Lock()

    async def learn(self) -> None:
        """Find out whether the server has to be asked for every language. The other requests wait for it."""
        async with self.learning:
            for path in ("api/core/sites", "api/core/communities/search/top"):
                if self.knows_all is not None:
                    break
                try:
                    await super()._request("GET", path, params={"size": 1, **self.ALL})
                except DSpaceApiError as error:
                    if error.dspace_error.status == 400:
                        self.knows_all = False
                else:
                    self.knows_all = True
            self.was_asked = True

    async def _request(self, method: str, path: str, **options: Any) -> httpx.Response:
        if self.PLACES.match(path):
            if not self.was_asked:
                await self.learn()
            if method == "PATCH" and options.get("json"):
                now = await self.check_places(path, options["json"])
                if self.knows_all:
                    options["json"] = await self.keep_levels(path, options["json"], now)
            if self.knows_all and "projection=" not in path:
                if "?" in path:
                    # A link to another page. The parameters of a request would take the place of its own
                    path = f"{path}&{urlencode(self.ALL)}"
                else:
                    options["params"] = {**(options.get("params") or {}), **self.ALL}
        return await super()._request(method, path, **options)

    async def levels_of(self, uuid: str) -> dict[tuple[str, int], int]:
        """The levels of security of the metadata of an item, by the field and the place. Most values have none."""
        found = (await self._request("GET", f"api/core/items/{uuid}")).json().get("metadata") or {}
        return {
            (field, place): value["securityLevel"]
            for field, values in found.items()
            for place, value in enumerate(values)
            if value.get("securityLevel") is not None
        }

    async def keep_levels(
        self, path: str, patches: list[dict[str, Any]], now: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        """The same changes, with the level of security that each value has now."""
        if not any(without_level(patch) for patch in patches):
            return patches
        if any(str(patch["path"]).startswith("/sections/") for patch in patches):
            now = await self.item_of(path, patches)
        # As it is after each change, because one can change the place of the next one
        after = copy.deepcopy((now or (await self._request("GET", path)).json()).get("metadata")) or {}
        kept = []
        for patch in patches:
            _, *names = str(patch["path"]).split("/")
            # In a submission the name of the step comes before the one of the field
            field, *place = names[2 if names[0] == "sections" else 1 :] or [""]
            is_value = names[0] in ("metadata", "sections") and "." in field and len(place) < 2
            kept.append(follow(after.setdefault(field, []), "".join(place), patch) if is_value else patch)
        return kept

    async def item_of(self, path: str, patches: list[dict[str, Any]]) -> dict[str, Any]:
        """The item of a submission. The submission has all its values, but doesn't say which ones are restricted."""
        requests = (super(Client, self)._request("GET", one, params=self.ALL) for one in (path, f"{path}/item"))
        submission, item = [answer.json() for answer in await asyncio.gather(*requests)]
        for patch in patches:
            _, _, step, *names = str(patch["path"]).split("/")
            values = ((submission.get("sections") or {}).get(step) or {}).get(names[0] if names else "")
            seen = (item.get("metadata") or {}).get(names[0] if names else "", [])
            if isinstance(values, list) and "." in names[0] and len(seen) < len(values):
                raise ServerProblem(
                    f"Some values of {names[0]} are restricted, and the server doesn't tell you which ones, so nothing "
                    "was changed. Everyone would see them. An administrator of the site can change them."
                )
        return item

    async def check_places(self, path: str, patches: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Refuse to change values by their places when some can be hidden. The answer is the object, if it was read."""
        parts = [str(patch.get(name) or "").split("/") for patch in patches for name in ("path", "from")]
        # Adding at the end changes no other
        fields = {part[2] for part in parts if len(part) > 2 and part[1] == "metadata" and part[3:] != ["-"]}
        if not fields:
            return None
        if self.knows_all is None:
            await self.learn()
        if self.knows_all is None:
            raise ServerProblem(
                "The server doesn't say whether it hides values in other languages, so nothing was changed. "
                "The change could go to the wrong value."
            )
        if self.knows_all and not self.sees_all_levels:
            now = (await self._request("GET", path)).json()
            for field in fields:
                places = [value.get("place") for value in (now.get("metadata") or {}).get(field, [])]
                if places != list(range(len(places))):
                    raise ServerProblem(
                        f"The server hides some values of {field} from you, so nothing was changed. The change could "
                        "go to the wrong value. An administrator of the site sees all of them."
                    )
            return now
        return None


def without_level(patch: dict[str, Any]) -> bool:
    """Whether a change writes over a value, or a whole field, without saying its level of security."""
    if patch["op"] == "add" and str(patch["path"]).endswith("/-"):
        return False
    new = patch.get("value")
    values = new if isinstance(new, list) else [new]
    return any(isinstance(one, dict) and "value" in one and one.get("securityLevel") is None for one in values)


def follow(values: list[Any], place: str, patch: dict[str, Any]) -> dict[str, Any]:
    """Do a change in the values of a field, as the server does. The answer is the change with the levels in it."""
    new = patch.get("value")
    match patch["op"]:
        case "remove":
            if place.isdecimal():
                del values[int(place) : int(place) + 1]
            else:
                values.clear()
        case "move":
            start = str(patch.get("from") or "").rsplit("/", 1)[-1]
            if start.isdecimal() and place.isdecimal() and int(start) < len(values):
                values.insert(int(place), values.pop(int(start)))
        case "add" if place:
            values.insert(int(place) if place.isdecimal() else len(values), new)
        case "replace" if place.isdecimal() and int(place) < len(values):
            new = with_level(new, values[int(place)])
            values[int(place)] = new
        case "add" | "replace" if not place and isinstance(new, list):
            # The whole field. A value is the one with the same text, or else the one that was in its place
            known = {one.get("value"): one for one in reversed(values) if isinstance(one, dict)}
            old = [*values, *[None] * len(new)]
            new = [
                with_level(one, known.get(one.get("value")) or old[index]) if isinstance(one, dict) else one
                for index, one in enumerate(new)
            ]
            values[:] = new
    return {**patch, "value": new} if "value" in patch else patch


def with_level(new: Any, old: Any) -> Any:
    level = old.get("securityLevel") if isinstance(old, dict) else None
    if level is None or not isinstance(new, dict) or new.get("securityLevel") is not None:
        return new
    return {**new, "securityLevel": level}


async def open_client(address: str) -> AsyncDSpaceClient:
    return await Client(address, timeout=TIMEOUT).connect()


async def connect(address: str) -> tuple[AsyncDSpaceClient, str]:
    """Open a server by the address of its REST API or of its web interface. Also returns the address that worked."""
    address = complete(address)
    try:
        host = urlsplit(address).hostname
    except ValueError:
        host = None
    if not host or not address.startswith(("http://", "https://")):
        raise ServerProblem("Type the address of a DSpace site, such as demo.dspace.org")
    for candidate in (address, f"{address}/server"):
        try:
            return await open_client(candidate), candidate
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise ServerProblem(explain(error) if isinstance(error, httpx.HTTPError) else str(error)) from error
        except DSpaceAddressError:
            # Something answered, but not a DSpace. Another address of the same site may be the right one
            continue
    if found := await _address_in_web_interface(address):
        try:
            return await open_client(found), found
        except Exception as error:
            raise ServerProblem(f"The REST API of this site, {found}, does not answer. {explain(error)}") from error
    raise ServerProblem("There is no DSpace 7 or later at this address.")


async def _address_in_web_interface(address: str) -> str | None:
    """The web interface has a file that says where its REST API is, for the browser to read."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as browser:
            response = await browser.get(f"{address}/assets/config.json")
        rest = response.raise_for_status().json()["rest"]
        scheme = "https" if rest["ssl"] else "http"
        found = f"{scheme}://{rest['host']}:{int(rest['port'])}/{rest['nameSpace'].strip('/')}"
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        return None
    # A site that is safe should not lead to one that is not
    return None if address.startswith("https://") and scheme == "http" else found.replace(":443/", "/")


class Upload(io.FileIO):
    """A file that knows how much of it was read, to show how far its upload is."""

    def __init__(self, path: Path):
        super().__init__(path)
        self.path = path
        self.size = path.stat().st_size

    @property
    def part(self) -> float:
        try:
            return min(self.tell() / self.size, 1) if self.size else 1
        except ValueError:
            # It was closed just now
            return 1
