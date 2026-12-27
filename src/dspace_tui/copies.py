"""Asking for a copy of the files that are closed to the person."""

from collections.abc import Sequence

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceBitstream
from dspace import DSpaceObject
from textual.app import ComposeResult
from textual.widgets import Input
from textual.widgets import Select
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui.connection import together
from dspace_tui.dialogs import Editor

CAN_ASK = "canRequestACopy"
# The address of each file goes in the one of the request, which can't be too long
AT_ONCE = 25


async def has_closed_files(client: AsyncDSpaceClient, user: str | None, item: DSpaceObject) -> bool:
    """Whether there is a file that the person can't open, but can ask for."""
    try:
        return bool((await client.get_authorizations_of_objects([item], user, [CAN_ASK])).objects)
    except DSpaceApiError:
        # The list of the files is worth more than this
        return False


async def closed_files(client: AsyncDSpaceClient, user: str | None, files: Sequence[DSpaceBitstream]) -> frozenset[str]:
    """The files that the person can't open, but can ask for."""

    async def ask(some: Sequence[DSpaceBitstream]) -> list[str]:
        rights = await client.get_authorizations_of_objects(list(some), user, [CAN_ASK], size=len(some))
        return [file.uuid for file in some if any(one.id.endswith(file.uuid) for one in rights.objects)]

    answers = await together(ask, [files[start : start + AT_ONCE] for start in range(0, len(files), AT_ONCE)])
    return frozenset(uuid for answer in answers if not isinstance(answer, Exception) for uuid in answer)


async def needs_captcha(client: AsyncDSpaceClient) -> bool:
    """Whether the server wants a sum from the computer before it takes the request, which keeps robots away."""
    try:
        found = await client.get_configuration("request.item.create.captcha")
    except DSpaceApiError as error:
        if error.dspace_error.status == 404:
            return False
        raise
    return [str(value).lower() for value in found] == ["true"]


class CopyForm(Editor):
    """What goes in the email to who can send the files."""

    DOING = "Sending…"

    def __init__(self, item: DSpaceObject, file: DSpaceBitstream, asks_who: bool):
        super().__init__("Ask for a copy", "This file is not open to you. Who takes care of the item gets an email.")
        self.item = item
        self.file = file
        # The server knows who is logged in
        self.asks_who = asks_who

    def compose_fields(self) -> ComposeResult:
        name = objects.one_line(self.file.name) or "Without a name"
        what = Select([(name, "one"), ("Every file of the item", "all")], allow_blank=False, id="what", classes="box")
        what.border_title = "What"
        yield what
        if self.asks_who:
            for box, title in (("name", "Your name"), ("email", "Your email")):
                widget = Input(id=box, classes="box")
                widget.border_title = title
                yield widget
        message = TextArea(classes="box")
        message.border_title = "Message"
        yield message

    def submitted(self) -> None:
        self.focus_next()

    @property
    def changed(self) -> bool:
        return any(box.value.strip() for box in self.query(Input)) or bool(self.query_one(TextArea).text.strip())

    async def save(self) -> None:
        name = email = None
        if self.asks_who:
            name, email = (self.query_one(box, Input).value.strip() for box in ("#name", "#email"))
            if not name:
                self.query_one("#name").focus()
                raise ValueError("Write your name, so that they know who asks.")
            if "@" not in email:
                self.query_one("#email").focus()
                raise ValueError("Write your email, which is where the files go.")
        file = self.file if self.query_one(Select).value == "one" else None
        message = self.query_one(TextArea).text.strip()
        await self.app.change(self.send, file, email, name, message)

    async def send(self, file: DSpaceBitstream | None, email: str | None, name: str | None, message: str) -> None:
        client = self.app.client
        captcha = await client.solve_captcha() if await needs_captcha(client) else None
        await client.request_copy(self.item, file, email=email, name=name, message=message, captcha=captcha)
