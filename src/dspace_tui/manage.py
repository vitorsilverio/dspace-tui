"""What someone may do with an object of the repository, and the windows and screens to do it."""

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Select
from textual.widgets import Static
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Editor
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The metadata that dspace-angular asks for in its forms, and whether it can be long
COMMUNITY = {
    "dc.title": ("Name", False),
    "dc.description.abstract": ("Short description", False),
    "dc.description": ("Introduction, which can have HTML", True),
    "dc.description.tableofcontents": ("News, which can have HTML", True),
    "dc.rights": ("Copyright", True),
}
COLLECTION = {**COMMUNITY, "dc.rights.license": ("License that people grant when they submit, if not the usual", True)}
FILE = {"dc.title": ("Name", False), "dc.description": ("Description", False)}

NOT_NOW = "Someone else changed this while you were here. Go back to see how it is now."


async def allowed(client: AsyncDSpaceClient, user: str | None, obj: DSpaceObject, *features: str) -> frozenset[str]:
    """Which of the features the server lets a user do with an object. Without a user it is for everyone."""
    found = await client.get_authorizations_of_objects([obj], user, list(features), size=len(features))
    # The id has the user, if any, the feature, the type and the object
    return frozenset(name for name in features if any(f"_{name}_" in f"_{one.id}_" for one in found.objects))


async def fetch(client: AsyncDSpaceClient, obj: DSpaceObject) -> DSpaceObject:
    """The object as it is now."""
    if obj.type == "itemtemplate":
        return await client.get_item_template(obj)
    return await getattr(client, f"get_{obj.type}")(obj)


async def update(client: AsyncDSpaceClient, obj: DSpaceObject, patches: list[MetadataPatch]) -> DSpaceObject:
    if obj.type == "itemtemplate":
        return await client.update_item_template(obj, patches)
    return await getattr(client, f"update_{obj.type}_metadata")(obj, patches)


def values_in(obj: DSpaceObject, field: str) -> list[Metadata]:
    return (obj.metadata or {}).get(field, [])


def patches_of(obj: DSpaceObject, texts: dict[str, str]) -> list[MetadataPatch]:
    """What to tell the server so that the first value of each field is the text. The other values stay."""
    patches = []
    for field, text in texts.items():
        old = next(iter(values_in(obj, field)), None)
        if text == objects.clean(old.value if old else ""):
            continue
        if not text:
            patches.append(MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{field}/0"))
        elif old:
            new = Metadata(value=text, language=old.language)
            patches.append(MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/{field}/0", value=new))
        else:
            patches.append(
                MetadataPatch(op=PatchOperation.ADD, path=f"/metadata/{field}/-", value=Metadata(value=text))
            )
    return patches


class ObjectEditor(Editor):
    """The usual metadata of a community, a collection or a file, to create it or to change it.

    What the server answered is in ``saved``.
    """

    def __init__(
        self,
        title: str,
        fields: dict[str, tuple[str, bool]],
        obj: DSpaceObject | None = None,
        create: Callable[[dict[str, str]], Awaitable[DSpaceObject]] | None = None,
        kinds: Sequence[str] = (),
    ):
        super().__init__(title)
        self.fields = fields
        self.obj = obj
        self.create = create
        # The types of entity that a new collection can be for
        self.kinds = kinds
        self.saved: DSpaceObject | None = None

    def compose_fields(self) -> ComposeResult:
        for name, (label, is_long) in self.fields.items():
            found = values_in(self.obj, name) if self.obj else []
            text = objects.clean(found[0].value) if found else ""
            # A text with paragraphs doesn't fit in one line, wherever it is
            is_long = is_long or "\n" in text
            widget = TextArea(text, classes="box") if is_long else Input(text, classes="box", select_on_focus=False)
            widget.border_title = Content(label)
            widget.metadata = name
            yield widget
        if self.kinds:
            select = Select([(kind, kind) for kind in self.kinds], prompt="Any", classes="box")
            select.border_title = "Kind of item. It can't change later"
            yield select

    def on_mount(self) -> None:
        self.start = self.texts

    @property
    def texts(self) -> dict[str, str]:
        found = {widget.metadata: widget.text for widget in self.query(TextArea)}
        found |= {widget.metadata: widget.value for widget in self.query(Input)}
        return {name: found[name].strip() for name in self.fields}

    @property
    def changed(self) -> bool:
        return self.texts != self.start

    def submitted(self) -> None:
        # There are more fields, so enter goes to the next one
        self.focus_next()

    async def save(self) -> None:
        texts = self.texts
        if not texts["dc.title"]:
            raise ValueError("It needs a name.")
        client = self.app.client
        if self.obj is None:
            metadata = {name: text for name, text in texts.items() if text}
            if self.kinds and isinstance(kind := self.query_one(Select).value, str):
                metadata["dspace.entity.type"] = kind
            self.saved = await self.app.change(self.create, metadata)
            return
        wanted = {name: text for name, text in texts.items() if text != self.start[name]}
        now = await self.app.ask(fetch, client, self.obj)
        if any(values_in(now, name)[:1] != values_in(self.obj, name)[:1] for name in wanted):
            raise ValueError(NOT_NOW)
        patches = patches_of(self.obj, wanted)
        self.saved = await self.app.change(update, client, self.obj, patches) if patches else now


class Confirmation(Editor):
    """For what takes a lot with it: the person has to type a word."""

    BINDINGS = [Binding("ctrl+s", "save", "Delete", priority=True)]
    WORD = "delete"

    def __init__(self, title: str, text: str, do: Callable[[], Awaitable[Any]]):
        super().__init__(title, f"{text}\n\nType {self.WORD} and press enter to go on.")
        self.do = do

    def compose_fields(self) -> ComposeResult:
        yield Input(classes="box")

    async def save(self) -> None:
        if self.query_one(Input).value.strip().lower() != self.WORD:
            raise ValueError(f"Type {self.WORD}, or press escape to leave it as it is.")
        await self.app.change(self.do)


async def do_each(
    screen: ServerScreen,
    widget: Widget,
    things: Sequence[Any],
    do: Callable[[Any], Awaitable[Any]],
    done: str,
    goes_on: Callable[[], bool] = lambda: True,
) -> list[Any]:
    """Change many things, each of them with a ``title``. The answer is the ones that were done.

    It does one at a time, so that it can stop when the person asks, or when the login runs out.
    """
    good, bad = [], []
    for number, thing in enumerate(things, 1):
        if not goes_on():
            break
        if len(things) > 1:
            widget.border_subtitle = f"{number:,} of {len(things):,}"
        try:
            await screen.app.change(do, thing)
        except LoginEnded:
            bad.append("Your login ran out.")
            break
        except ServerProblem as problem:
            bad.append(f"{thing.title}: {problem}")
        else:
            good.append(thing)
    if good:
        text = f"{len(good):,} of {len(things):,}" if len(things) > 1 else good[0].title
        screen.notify(text, title=done, markup=False)
    if bad:
        text = "\n".join(bad[:3]) + (f"\nand {len(bad) - 3:,} more" if len(bad) > 3 else "")
        screen.notify(text, title="Not done", severity="error", markup=False)
    return good


class ManageList(FormList):
    """What an object has."""

    BINDINGS = [Binding("enter", "select", "Change")]


class ManageScreen(ServerScreen):
    """A list of what an object has, to change it. Each change is saved at once."""

    AUTO_FOCUS = "#form"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("delete,backspace", "delete", "Remove", key_display="del"),
        *QUIET,
    ]
    NAME = ""
    LIST = ManageList

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__()
        self.obj = obj
        self.tab = tab

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield self.LIST(id="form", classes="box")
            yield Static(id="help", classes="box side", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.show_title()
        self.query_one("#help").border_title = "Details"
        self.action_reload()

    def action_reload(self) -> None:
        self.start(self.load())

    async def load(self) -> None:
        """Ask the server for what it has, and show it."""

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(f"{self.NAME}: {objects.title(self.obj)}")

    def show_rows(self, rows: Sequence[Row], empty: str = "") -> None:
        """Show what there is, or a sentence when there is nothing."""
        # What it is about can have another name now
        self.show_title()
        widget = self.query_one("#form", FormList)
        if any(not row.is_heading for row in rows):
            widget.show(rows)
        else:
            widget.rows = []
            widget.say(empty)
        # The cursor can be on the same line, with something else in it
        self.show_details()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self.show_details()

    def show_details(self) -> None:
        row = self.query_one("#form", FormList).current
        self.query_one("#help", Static).update(row.help if row else "")
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "delete":
            row = self.query_one("#form", FormList).current if self.is_mounted else None
            return row is not None and row.delete is not None
        return True

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        row = self.query_one("#form", FormList).current
        if row and row.open:
            row.open()

    def action_delete(self) -> None:
        self.query_one("#form", FormList).current.delete()

    def reload_after(self, done: bool | None) -> None:
        """For the windows that say whether they changed something."""
        if done:
            self.action_reload()

    def change(self, function: Callable[..., Awaitable[Any]], *args: Any) -> None:
        """Do something, and show how it is after it."""

        async def do() -> None:
            await attempt(self, function, *args)
            self.action_reload()

        # Leaving a change in the middle would hide whether it was done
        self.run_worker(do(), group="change")


async def attempt(screen: ServerScreen, function: Callable[..., Awaitable[Any]], *args: Any, done: str = "") -> bool:
    """Do a change that has no window of its own to say what went wrong."""
    try:
        await screen.app.change(function, *args)
    except LoginEnded:
        screen.notify("Your login ran out, so this was not done.", severity="error")
        return False
    except ServerProblem as problem:
        screen.notify(str(problem), title="Not done", severity="error", markup=False)
        return False
    if done:
        screen.notify(done, markup=False)
    return True
