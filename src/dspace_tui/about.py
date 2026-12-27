"""What a repository says about itself: its version, its rules, and how to write to who takes care of it."""

import asyncio
from collections.abc import Iterator
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static
from textual.widgets import TextArea
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui import texts
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import Question
from dspace_tui.manage import allowed
from dspace_tui.manage import values_in
from dspace_tui.motion import Status

FEEDBACK = "canSendFeedback"


def page_of(site: str, path: str) -> str:
    """A page of the web interface that is about no object, when the server says where the interface is."""
    site = objects.one_line(site).rstrip("/")
    return f"{site}/{path}" if site.startswith(("http://", "https://")) else ""


def in_language(values: list[Metadata], language: str) -> str:
    """The text in the language of the person, in the one of the repository, or in the one that there is."""
    wanted = [language, language.partition("-")[0].partition("_")[0], None, ""]
    values = sorted(values, key=lambda value: wanted.index(value.language) if value.language in wanted else len(wanted))
    return objects.clean(values[0].value) if values else ""


def has_accepted(person: DSpaceObject) -> bool:
    return objects.first(person, texts.ACCEPTED) == "true"


async def accept(client: AsyncDSpaceClient, user: str) -> None:
    """The same mark that the web interface leaves, so that it doesn't ask again."""
    person = await client.get_eperson(user)
    old = values_in(person, texts.ACCEPTED)
    value = Metadata(value="true")
    path = f"/metadata/{texts.ACCEPTED}/{'0' if old else '-'}"
    patch = MetadataPatch(op=PatchOperation.REPLACE if old else PatchOperation.ADD, path=path, value=value)
    await client.update_eperson_metadata(person, [patch])


class Feedback(Editor):
    """A message to who takes care of the repository."""

    DOING = "Sending…"

    def __init__(self, email: str, page: str):
        super().__init__("Write to the repository", "It goes by email to who takes care of the repository.")
        self.email = email
        self.page = page

    def compose_fields(self) -> ComposeResult:
        email = Input(self.email, placeholder="Where the answer goes", id="email", classes="box", select_on_focus=False)
        email.border_title = "Your email"
        yield email
        message = TextArea(classes="box")
        message.border_title = "Message"
        yield message

    def on_mount(self) -> None:
        if self.email:
            self.query_one(TextArea).focus()

    def submitted(self) -> None:
        self.focus_next()

    @property
    def changed(self) -> bool:
        return bool(self.query_one(TextArea).text.strip())

    async def save(self) -> None:
        email, message = self.query_one(Input).value.strip(), self.query_one(TextArea).text.strip()
        if "@" not in email:
            self.query_one(Input).focus()
            raise ValueError("Write your email, so that they can answer.")
        if not message:
            raise ValueError("Write something first.")
        await self.app.change(self.app.client.send_feedback, email, message, self.page or None)


class AboutScreen(ModalScreen[None]):
    """The repository, and what it has for who uses it."""

    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def __init__(self):
        super().__init__()
        self.site: DSpaceObject | None = None
        self.person: DSpaceObject | None = None

    def compose(self) -> ComposeResult:
        info = self.app.client.api_info
        lines = [
            (objects.one_line(info.dspaceVersion), "$foreground 60%"),
            ("\n\nThe server\n", "$foreground 60%"),
            self.app.address,
        ]
        if page := page_of(info.dspaceUI, ""):
            lines += [("\n\nThe web interface\n", "$foreground 60%"), page.rstrip("/")]
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(objects.one_line(info.dspaceName))
            yield Static(Content.assemble(*lines))
            yield OptionList(classes="box")
            yield Status(classes="message")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(OptionList).display = False
        self.run_worker(self.load())

    async def load(self) -> None:
        client, session = self.app.client, self.app.session
        user = session.user if session else None
        message = self.query_one(".message", Status)
        message.wait("Loading…")

        async def find() -> tuple[Any, ...]:
            site = await texts.read_site(client)
            may, person = await asyncio.gather(allowed(client, user, site, FEEDBACK), self.who(user))
            return site, person, FEEDBACK in may

        try:
            self.site, self.person, can_write = await self.app.ask(find)
        except ServerProblem as problem:
            message.say(str(problem), "$text-error")
            return
        message.say("")
        options = self.query_one(OptionList)
        options.set_options(self.options(can_write))
        options.display = True
        options.highlighted = options.highlighted or 0
        options.focus()

    async def who(self, user: str | None) -> DSpaceObject | None:
        return await self.app.client.get_eperson(user) if user else None

    def options(self, can_write: bool) -> Iterator[Option]:
        about = "What people accept to use the site"
        if self.person:
            about = "Accepted" if has_accepted(self.person) else "Not accepted yet"
        yield self.option("agreement", "User agreement", about)
        yield self.option("privacy", "Privacy statement", "What the site does with what it knows about people")
        if can_write:
            yield self.option("feedback", "Write to the repository", "A message to who takes care of it")

    @staticmethod
    def option(name: str, label: str, about: str) -> Option:
        return Option(Content.assemble(label, (f"\n{about}", "$foreground 60%")), id=name)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id == "agreement":
            show_agreement(self, self.site, self.person)
        elif event.option_id == "privacy":
            self.show_privacy()
        else:
            self.write()

    def show_privacy(self) -> None:
        text = "The server doesn't have this text. It is only in the web interface"
        page = page_of(self.app.client.api_info.dspaceUI, "info/privacy")
        self.app.push_screen(Question("Privacy statement", f"{text}, at {page}" if page else f"{text}."))

    def write(self) -> None:
        def sent(done: bool | None) -> None:
            if done:
                self.app.notify("Your message is on its way.")
                self.dismiss()

        session, page = self.app.session, page_of(self.app.client.api_info.dspaceUI, "home")
        self.app.push_screen(Feedback(session.email if session else "", page), sent)


def show_agreement(screen: Any, site: DSpaceObject, person: DSpaceObject | None) -> None:
    """The rules of the site, to accept them if the person hasn't yet."""
    app = screen.app
    text = in_language(values_in(site, texts.AGREEMENT), objects.first(person, "eperson.language") if person else "")
    if not text:
        page = page_of(app.client.api_info.dspaceUI, "info/end-user-agreement")
        text = "The repository has no agreement of its own. The web interface shows the one that comes with DSpace"
        text = f"{text}, at {page}" if page else f"{text}."
    # Nobody can accept it for someone else
    asks = person is not None and not has_accepted(person) and not app.myself

    async def do() -> None:
        try:
            await app.change(accept, app.client, person.uuid)
        except ServerProblem as problem:
            app.notify(str(problem), title="Not done", severity="error", markup=False)
        else:
            app.notify("You accepted the agreement.")
            if screen.is_attached:
                screen.run_worker(screen.load())

    def answer(yes: bool | None) -> None:
        if yes:
            app.run_worker(do(), group="agreement")

    app.push_screen(Question("User agreement", text, "I accept it" if asks else "", loses_something=True), answer)
