"""Talking to a DSpace server without blocking the interface."""

import asyncio
import io
import threading
from collections.abc import Callable
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from typing import TypeVar
from urllib.parse import urlsplit

import httpx
from dspace import DSpaceAddressError
from dspace import DSpaceApiError
from dspace import DSpaceAuthenticationError
from dspace import DSpaceClient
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


async def in_background(function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a call that blocks while the interface goes on.

    The thread is a daemon, unlike the ones of asyncio, so that leaving the app never waits for a slow server.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()

    def finish(result: T | None, error: BaseException | None) -> None:
        if future.cancelled():
            return
        if error is None:
            future.set_result(result)
        else:
            future.set_exception(error)

    def run() -> None:
        result, error = None, None
        try:
            result = function(*args, **kwargs)
        except Exception as raised:
            error = raised
        try:
            loop.call_soon_threadsafe(finish, result, error)
        except RuntimeError:
            # The app is already closed, so nobody is waiting for the answer
            pass

    threading.Thread(target=run, daemon=True).start()
    return await future


def together(function: Callable[..., T], things: Iterable[Any]) -> list[T | Exception]:
    """Call a function with each thing, several at the same time, and wait for all. For use in the background.

    What goes wrong takes the place of the answer.
    """

    def run(thing: Any) -> T | Exception:
        try:
            return function(thing)
        except Exception as error:
            return error

    # A few at a time, because an item can have hundreds of files
    with ThreadPoolExecutor(AT_ONCE) as threads:
        return list(threads.map(run, things))


async def ask(function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Call a method of dspace-client in the background. Whatever goes wrong becomes a ServerProblem."""
    try:
        return await in_background(function, *args, **kwargs)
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


async def connect(address: str) -> tuple[DSpaceClient, str]:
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
            return await in_background(DSpaceClient, candidate, timeout=TIMEOUT), candidate
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise ServerProblem(explain(error) if isinstance(error, httpx.HTTPError) else str(error)) from error
        except DSpaceAddressError:
            # Something answered, but not a DSpace. Another address of the same site may be the right one
            continue
    if found := await in_background(_address_in_web_interface, address):
        try:
            return await in_background(DSpaceClient, found, timeout=TIMEOUT), found
        except Exception as error:
            raise ServerProblem(f"The REST API of this site, {found}, does not answer. {explain(error)}") from error
    raise ServerProblem("There is no DSpace 7 or later at this address.")


def _address_in_web_interface(address: str) -> str | None:
    """The web interface has a file that says where its REST API is, for the browser to read."""
    try:
        response = httpx.get(f"{address}/assets/config.json", timeout=TIMEOUT, follow_redirects=True)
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
