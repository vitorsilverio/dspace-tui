"""The logo of a community or a collection."""

import asyncio
import mimetypes
from collections.abc import Awaitable
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceBitstream
from dspace import DSpaceObject

from dspace_tui import objects
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Question
from dspace_tui.manage import attempt
from dspace_tui.widgets import ServerScreen


async def find_logo(client: AsyncDSpaceClient, obj: DSpaceObject) -> DSpaceBitstream | None:
    return await getattr(client, f"get_{obj.type}_logo")(obj)


async def put_logo(client: AsyncDSpaceClient, obj: DSpaceObject, path: Path) -> None:
    """Give it a logo in the place of the one that it has."""
    content = await asyncio.to_thread(path.read_bytes)
    send = getattr(client, f"set_{obj.type}_logo")
    if not (old := await find_logo(client, obj)):
        await send(obj, content, name=path.name)
        return
    # The server only takes a logo when there is none, so the old one comes back if it refuses the new one
    before = await client.get_bitstream_content(old)
    await client.delete_bitstream(old)
    try:
        await send(obj, content, name=path.name)
    except Exception:
        # What matters to the person is why the new one didn't go
        with suppress(Exception):
            await send(obj, before, name=old.name or "logo")
        raise


async def change_logo(screen: ServerScreen, obj: DSpaceObject, changed: Callable[[], Any]) -> None:
    """Ask for another logo, or take out the one that it has."""
    found: list[DSpaceBitstream | None] = []

    async def find() -> None:
        found.append(await find_logo(screen.client, obj))

    if not await attempt(screen, find):
        return
    old = found[0]

    def do(function: Callable[..., Awaitable[Any]], *args: Any, done: str) -> None:
        async def work() -> None:
            if await attempt(screen, function, *args, done=done):
                changed()

        # Leaving a change in the middle would hide whether it was done
        screen.run_worker(work(), group="change")

    def put(path: Path | None) -> None:
        if path is None:
            return
        # The server takes any file, and then the pages have a broken picture
        if not (mimetypes.guess_type(path.name)[0] or "").startswith("image/"):
            screen.notify(f"{path.name} is not a picture.", severity="warning", markup=False)
            return
        do(put_logo, screen.client, obj, path, done="It has a new logo")

    def remove(sure: bool | None) -> None:
        if sure:
            do(screen.client.delete_bitstream, old, done="It has no logo now")

    def choose(chosen: str | None) -> None:
        if chosen == "put":
            screen.app.push_screen(FileChooser("Choose a picture"), put)
        elif chosen == "remove":
            text = f"{objects.title(obj)}\n\nThe picture is deleted from the repository."
            screen.app.push_screen(Question("Remove its logo", text, "Remove it", loses_something=True), remove)

    if old:
        choices = {"put": "Put another picture in its place…", "remove": "Remove it…"}
        screen.app.push_screen(Choice("Its logo", choices), choose)
    else:
        choose("put")
