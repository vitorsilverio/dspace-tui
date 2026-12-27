"""Talking to a DSpace server without blocking the interface."""

import asyncio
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
        # The server answers 403 and not 401 to someone who is logged in and still may not
        problem = LoginNeeded if error.dspace_error.status == 401 else ServerProblem
        raise problem(explain(error)) from error
    except Exception as error:
        raise ServerProblem(explain(error)) from error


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
    all of them, so with some hidden it would go to the wrong one.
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
            if method == "PATCH":
                await self.check_places(path, options.get("json") or [])
            if self.knows_all and "projection=" not in path:
                if "?" in path:
                    # A link to another page. The parameters of a request would take the place of its own
                    path = f"{path}&{urlencode(self.ALL)}"
                else:
                    options["params"] = {**(options.get("params") or {}), **self.ALL}
        return await super()._request(method, path, **options)

    async def check_places(self, path: str, patches: list[dict[str, Any]]) -> None:
        """Refuse to change values by their places when some can be hidden."""
        parts = [str(patch.get(name) or "").split("/") for patch in patches for name in ("path", "from")]
        # Adding at the end changes no other
        fields = {part[2] for part in parts if len(part) > 2 and part[1] == "metadata" and part[3:] != ["-"]}
        if not fields:
            return
        if self.knows_all is None:
            await self.learn()
        if self.knows_all is None:
            raise ServerProblem(
                "The server doesn't say whether it hides values in other languages, so nothing was changed. "
                "The change could go to the wrong value."
            )
        if self.knows_all and not self.sees_all_levels:
            found = (await self._request("GET", path)).json().get("metadata") or {}
            for field in fields:
                places = [value.get("place") for value in found.get(field, [])]
                if places != list(range(len(places))):
                    raise ServerProblem(
                        f"The server hides some values of {field} from you, so nothing was changed. The change could "
                        "go to the wrong value. An administrator of the site sees all of them."
                    )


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
