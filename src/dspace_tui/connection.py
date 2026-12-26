"""Talking to a DSpace server without blocking the interface."""

import asyncio
import threading
from collections.abc import Callable
from typing import Any
from typing import TypeVar

from dspace import DSpaceApiError
from dspace import DSpaceClient
from httpx import HTTPError
from httpx import InvalidURL

T = TypeVar("T")

# Shorter than what dspace-client waits, because someone is looking at the screen
TIMEOUT = 30


class ConnectionProblem(Exception):
    """The server could not be reached or gave no useful answer. The message is for the person to read."""


async def in_background(function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a call of dspace-client, which blocks, while the interface goes on.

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


async def connect(address: str) -> DSpaceClient:
    """Open a server by the address of its REST API. Without a scheme, it is https."""
    address = address.strip()
    if "://" not in address:
        address = f"https://{address}"
    try:
        return await in_background(DSpaceClient, address, timeout=TIMEOUT)
    except DSpaceApiError as error:
        raise ConnectionProblem(f"The server answered {error.dspace_error.status}. Is this its REST API?") from error
    except HTTPError as error:
        raise ConnectionProblem(f"The server could not be reached: {error}") from error
    except (InvalidURL, ValueError, TypeError) as error:
        # An answer that is not JSON, or JSON that dspace-client does not recognize
        raise ConnectionProblem("There is no DSpace REST API at this address. It usually ends with /server") from error
