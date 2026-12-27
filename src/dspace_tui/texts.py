"""The texts of the site: what the pages of the web interface say, and the agreement of its users."""

from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Input
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import metadata_fields
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import Question
from dspace_tui.manage import NOT_NOW
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.manage import values_in
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.widgets import ServerScreen

AGREEMENT = "dc.rights"
# Who accepted the agreement has this one
ACCEPTED = "dspace.agreements.end-user"


@dataclass(frozen=True)
class Text:
    """A field of the site, with what it is for."""

    id: str
    name: str
    about: str


TEXTS = [
    Text("dspace.cms.home-header", "Header of the home page", "At the top of the home page"),
    Text("dspace.cms.home-news", "News of the home page", "Below the header of the home page"),
    Text("dspace.cms.footer", "Footer", "At the bottom of every page"),
    Text(AGREEMENT, "User agreement", "What people accept to use the site"),
]


async def read_site(client: AsyncDSpaceClient) -> DSpaceObject:
    return (await client.get_sites(size=1)).objects[0]


async def texts_of(client: AsyncDSpaceClient) -> list[Text]:
    """The ones that this version of DSpace has. Only the agreement is older than DSpace 10."""
    known = {one.full_name for one in await metadata_fields(client)}
    return [one for one in TEXTS if one.id in known]


class TextEditor(Editor):
    """A text in one language."""

    def __init__(self, text: Text, old: Metadata | None, taken: set[str], send: Callable[[Metadata], Awaitable[None]]):
        super().__init__(text.name, f"{text.about}. The pages can show Markdown or HTML.")
        self.old = old
        # The languages that have one already
        self.taken = taken
        self.send = send

    def compose_fields(self) -> ComposeResult:
        text = TextArea(objects.clean(self.old.value) if self.old else "", classes="box long")
        text.border_title = "Text"
        yield text
        language = objects.one_line(self.old.language) if self.old else ""
        widget = Input(language, placeholder="Such as en, or nothing", id="language", classes="box")
        widget.border_title = "Language"
        yield widget

    def on_mount(self) -> None:
        self.start = self.written

    @property
    def written(self) -> tuple[str, str]:
        return self.query_one(TextArea).text.strip(), self.query_one(Input).value.strip()

    @property
    def changed(self) -> bool:
        return self.written != self.start

    async def save(self) -> None:
        text, language = self.written
        if not text:
            raise ValueError("Write the text first. To take it out, press del in the list.")
        if language in self.taken:
            raise ValueError("There is a text in this language already.")
        await self.send(Metadata(value=text, language=language or None))


class TextScreen(ManageScreen):
    """A text of the site, in each language that it has."""

    BINDINGS = [Binding("a", "add", "Another language")]

    def __init__(self, text: Text, tab: str):
        super().__init__(DSpaceObject(type="site"), tab)
        self.text = text

    def show_title(self) -> None:
        self.query_one("#form").border_title = self.text.name

    async def load(self) -> None:
        if found := await self.fill(self.query_one("#form", FormList), read_site, self.client):
            self.obj = found
            self.show()

    def show(self) -> None:
        rows = [
            Row(
                objects.one_line(value.language) or "Without a language",
                objects.one_line(value.value),
                help=objects.clean(value.value),
                open=lambda place=place: self.write(place),
                delete=lambda place=place: self.ask_remove(place),
            )
            for place, value in enumerate(values_in(self.obj, self.text.id))
        ]
        self.show_rows(rows, f"The site has no text of its own here. {self.text.about}. Press a to write one.")

    def action_add(self) -> None:
        self.write(None)

    def write(self, place: int | None) -> None:
        values = values_in(self.obj, self.text.id)
        old = None if place is None else values[place]
        taken = {objects.one_line(value.language) for value in values if value is not old}

        async def send(value: Metadata) -> None:
            path = f"/metadata/{self.text.id}/{'-' if place is None else place}"
            operation = PatchOperation.ADD if place is None else PatchOperation.REPLACE
            await self.app.change(self.save, MetadataPatch(op=operation, path=path, value=value), place, old)

        def saved(done: bool | None) -> None:
            if done:
                self.show()
                self.ask_again()

        self.app.push_screen(TextEditor(self.text, old, taken, send), saved)

    async def save(self, patch: MetadataPatch, place: int | None, old: Metadata | None) -> None:
        """Change it, if it is still what the person saw."""
        now = await read_site(self.client)
        if place is not None and values_in(now, self.text.id)[place : place + 1] != [old]:
            raise ServerProblem(NOT_NOW)
        await self.client.update_site_metadata(now, [patch])
        self.obj = await read_site(self.client)

    def ask_remove(self, place: int) -> None:
        old = values_in(self.obj, self.text.id)[place]

        async def do() -> None:
            patch = MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{self.text.id}/{place}")
            if await attempt(self, self.save, patch, place, old):
                self.show()

        def remove(sure: bool | None) -> None:
            if sure:
                self.run_worker(do(), group="change")

        self.app.push_screen(
            Question("Remove this text", objects.clean(old.value), "Remove it", loses_something=True), remove
        )

    def ask_again(self) -> None:
        """Whoever accepted the agreement accepted the old one."""
        if self.text.id != AGREEMENT or not self.can_ask_again:
            return

        def answer(sure: bool | None) -> None:
            if sure:
                processes.begin(self, "metadata-deletion", {"-m": ACCEPTED})

        text = (
            "It is saved. The people who accepted the old one don't see the new one, unless you ask them again. Then "
            "everyone has to accept it before going on in the web interface."
        )
        self.app.push_screen(Question("User agreement", text, "Ask everyone again", loses_something=True), answer)

    @property
    def can_ask_again(self) -> bool:
        session = self.app.session
        return session is not None and "metadata-deletion" in session.scripts


class Texts(Section):
    """What the pages say."""

    name = "Texts of the site"
    group = "system"
    one = "text"
    creates = False
    deletes = False

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        site = await read_site(client)
        records = [self.record(one, site) for one in await texts_of(client)]
        return pick(records, text, page, size)

    @staticmethod
    def record(text: Text, site: DSpaceObject) -> Record:
        values = values_in(site, text.id)
        languages = [objects.one_line(value.language) or "no language" for value in values]
        return Record(text, text.name, text.about, ", ".join(languages) or "as it comes with DSpace")

    def screen(self, record: Record, tab: str) -> ServerScreen | None:
        return TextScreen(record.obj, tab)
