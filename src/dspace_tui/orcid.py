"""Connecting a profile with ORCID, which only lets people agree on its own site."""

import asyncio
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import urlencode
from urllib.parse import urlsplit

from dspace import AsyncDSpaceClient
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Footer

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.motion import Status

# How long the window stays open, in seconds
PATIENCE = 300


async def address_of(client: AsyncDSpaceClient, back: str) -> str:
    """The page of ORCID where someone agrees. It then goes to the address of the profile in the web interface."""
    names = ("orcid.authorize-url", "orcid.application-client-id", "orcid.scope")
    [page], [application], scopes = await asyncio.gather(*(client.get_configuration(name) for name in names))
    asked = {"client_id": application, "response_type": "code", "scope": " ".join(scopes), "redirect_uri": back}
    return f"{page}?{urlencode(asked)}"


def answer_in(address: str) -> str:
    """The code that ORCID gives to who agreed, which works once."""
    found = parse_qs(urlsplit(address).query)
    if code := found.get("code"):
        return code[0]
    if found.get("error") == ["access_denied"]:
        raise ServerProblem("You didn't agree on the site of ORCID, so nothing changed.")
    raise ServerProblem(f"ORCID refused it: {objects.one_line(found.get('error_description', ['it gave no code'])[0])}")


def wait_for_answer(address: str, back: str, given_up: threading.Event, browser: dict[str, Any] | None = None) -> str:
    """Open a window at ORCID, and wait for the address where it sends the person after that.

    It closes as soon as it goes there, so the web interface doesn't have to answer.
    """
    # Only who logs in or connects through a browser has it
    from playwright.sync_api import Error
    from playwright.sync_api import sync_playwright

    visited: list[str] = []
    with sync_playwright() as playwright:
        try:
            window = playwright.chromium.launch(**(browser or {"channel": "chrome", "headless": False}))
        except Error as error:
            raise ServerProblem("The window didn't open. It needs Chrome on this computer, with a screen.") from error
        try:
            page = window.new_context().new_page()
            page.on("request", lambda request: visited.append(request.url))
            deadline = time.monotonic() + PATIENCE
            try:
                page.goto(address, timeout=1000, wait_until="commit")
            except Error:
                # It goes on opening, or shows what is wrong
                pass
            while time.monotonic() < deadline and not given_up.is_set():
                if answer := next((one for one in visited if one.partition("?")[0] == back), None):
                    return answer_in(answer)
                if page.is_closed():
                    raise ServerProblem("The window was closed, so nothing changed.")
                try:
                    page.wait_for_timeout(200)
                except Error:
                    # The window was closed just now
                    pass
        finally:
            window.close()
    raise ServerProblem("ORCID took too long to answer, so nothing changed. Try again.")


async def connect(client: AsyncDSpaceClient, user: str, back: str) -> None:
    address, given_up = await address_of(client, back), threading.Event()
    try:
        code = await asyncio.to_thread(wait_for_answer, address, back, given_up)
    finally:
        # A thread can't be stopped from outside
        given_up.set()
    await client.connect_orcid(user, code)


class ConnectScreen(ModalScreen[bool]):
    """What is there while the person is at the site of ORCID. The answer is whether it is connected."""

    BINDINGS = [Binding("escape", "dismiss(False)", "Give up")]

    def __init__(self, work: Callable[[], Any]):
        super().__init__()
        self.work = work

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = "Connect with ORCID"
            yield Status(classes="message")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(Status).wait("Log in and agree in the window that opens. Your password goes only to ORCID.")
        self.run_worker(self.connect())

    async def connect(self) -> None:
        try:
            await self.app.ask(self.work)
        except ServerProblem as problem:
            self.query_one(Status).say(str(problem), "$text-error")
        else:
            self.dismiss(True)
