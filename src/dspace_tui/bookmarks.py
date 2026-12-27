"""The places that the person wants to come back to: items, communities, collections, searches and lists from A to Z.

Each server has its own. They are in the settings file, and ``bookmark`` in a screen says what leads back to it.
"""

from collections.abc import Awaitable
from collections.abc import Callable
from typing import TYPE_CHECKING
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.browse import BrowseScreen
from dspace_tui.checkup import FoundScreen
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.entities import Group
from dspace_tui.search import SORTS
from dspace_tui.search import WHAT
from dspace_tui.search import RelatedScreen
from dspace_tui.settings import Bookmark
from dspace_tui.settings import Settings
from dspace_tui.waiting import WaitingScreen
from dspace_tui.widgets import ServerList

if TYPE_CHECKING:
    from dspace_tui.app import DSpaceTui

KINDS = {
    "item": "Item",
    "community": "Community",
    "collection": "Collection",
    "search": "Search",
    "related": "Search",
    "found": "Search",
    "waiting": "Waiting submissions",
    "list": "List",
}
MISTAKE = "This bookmark has a mistake in the settings file."


class Gone(ServerProblem):
    """What a bookmark needs is not in the repository any more."""


def about(bookmark: Bookmark) -> str:
    """What it is, for the line under the name. The person can have changed the file, so nothing is sure."""
    where, parts = bookmark.where, [KINDS.get(bookmark.kind) or objects.readable(bookmark.kind)]
    if bookmark.kind == "list":
        parts += [f"from {where['starts']}" if where.get("starts") else ""]
    elif bookmark.kind not in ("item", "community", "collection"):
        parts += [f"“{where['words']}”" if where.get("words") else ""]
        parts += [WHAT[where["what"]][0].lower() if where.get("what") in WHAT else ""]
        parts += [objects.kind_name(str(where["type"])) if where.get("type") else ""]
        filters = where.get("filters") if isinstance(where.get("filters"), list) else []
        parts += [str(one["label"]) for one in filters if isinstance(one, dict) and one.get("label")]
        parts += [f"by {name.lower()}" if (name := SORTS.get(str(where.get("sort")).split(",")[0])) else ""]
    place = where.get("in")
    parts += [f"in {place['name']}" if isinstance(place, dict) and place.get("name") else ""]
    return objects.one_line(" · ".join(part for part in parts if part))


# Keeping one


def keep(app: "DSpaceTui", bookmark: Bookmark) -> None:
    """Ask for its name, and save it."""
    settings, address = app.settings, app.address
    old = next((one for one in settings.of(address) if one.is_same_as(bookmark)), None)

    async def save(new: dict[str, Any]) -> None:
        if not settings.keep(address, Bookmark(new["name"], bookmark.kind, bookmark.where)):
            raise ServerProblem(f"The file could not be written: {settings.path()}")

    hint = f"{about(bookmark)}\n\nPress B to see your bookmarks."
    form = Form(
        "Rename the bookmark" if old else "Add to the bookmarks",
        {"name": Box("Name", (old or bookmark).name, required=True)},
        save,
        hint=f"It is already there. {hint}" if old else hint,
    )
    app.push_screen(form, lambda done: app.notify("It is in your bookmarks.") if done else None)


# Opening one


async def find_place(client: AsyncDSpaceClient, uuid: str) -> DSpaceObject:
    try:
        found = await client.find_object(uuid)
    except DSpaceApiError as error:
        if error.dspace_error.status != 404:
            raise
        found = None
    if found is None:
        raise Gone("The repository doesn't have it any more.")
    return found


async def open_object(app: "DSpaceTui", bookmark: Bookmark, scope: DSpaceObject | None) -> None:
    app.open_object(await app.ask(find_place, app.client, bookmark.where["id"]))


async def open_search(app: "DSpaceTui", bookmark: Bookmark, scope: DSpaceObject | None) -> None:
    (await app.search_screen()).come_back_to(bookmark.where, scope)


async def open_related(app: "DSpaceTui", bookmark: Bookmark, scope: DSpaceObject | None) -> None:
    where = bookmark.where
    if bookmark.kind == "found":
        screen = FoundScreen("", where["within"], "", scope, app.tab)
    elif bookmark.kind == "related":
        screen = RelatedScreen(Group("", 0, [], where["within"]), "", app.tab)
    else:
        screen = WaitingScreen(app.tab, scope=scope)
    screen.heading = str(where.get("heading") or screen.heading)
    screen.prepare(where, scope)
    app.push_screen(screen)


async def open_list(app: "DSpaceTui", bookmark: Bookmark, scope: DSpaceObject | None) -> None:
    where, client = bookmark.where, app.client
    lists = await app.ask(lambda: every(client, client.get_browse_indexes(size=100)))
    index = next((one for one in lists if one.id == where["list"]), None)
    if index is None:
        raise Gone("The repository doesn't have this list any more.")
    screen = BrowseScreen(index, scope, app.tab)
    screen.starts, screen.backwards = str(where.get("starts") or ""), bool(where.get("backwards"))
    app.push_screen(screen)


OPEN: dict[str, Callable[["DSpaceTui", Bookmark, DSpaceObject | None], Awaitable[None]]] = {
    **dict.fromkeys(("item", "community", "collection"), open_object),
    "search": open_search,
    **dict.fromkeys(("related", "found", "waiting"), open_related),
    "list": open_list,
}


async def come_back(app: "DSpaceTui", bookmark: Bookmark) -> None:
    """Go to the place of a bookmark, or say why not."""
    if bookmark.kind not in OPEN:
        app.notify("Another version of dspace-tui made this bookmark, and this one can't open it.", severity="warning")
        return
    try:
        place = bookmark.where.get("in")
        scope = await app.ask(find_place, app.client, place["id"]) if place else None
        await OPEN[bookmark.kind](app, bookmark, scope)
    except Gone as problem:
        ask_to_remove(app, bookmark, str(problem))
    except ServerProblem as problem:
        app.notify(str(problem), title=objects.one_line(bookmark.name), severity="error", markup=False)
    except (KeyError, TypeError, ValueError, AttributeError):
        app.notify(MISTAKE, severity="error")


def ask_to_remove(
    app: "DSpaceTui", bookmark: Bookmark, text: str = "", then: Callable[[], None] = lambda: None
) -> None:
    def remove(sure: bool | None) -> None:
        if sure:
            app.settings.drop(app.address, bookmark)
            then()

    text = f"{objects.one_line(bookmark.name)}\n{about(bookmark)}\n\n{text}".strip()
    app.push_screen(Question("Bookmark", text, "Remove the bookmark"), remove)


class BookmarkList(ServerList):
    """The bookmarks, two lines each."""

    BINDINGS = [Binding("enter", "select", "Open")]

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.items: list[Bookmark] = []

    @property
    def chosen(self) -> Bookmark | None:
        return self.items[self.highlighted] if self.items and self.highlighted is not None else None

    def show(self, items: list[Bookmark], empty: str) -> None:
        place, self.items = self.highlighted or 0, items
        if not items:
            self.say(empty)
            return
        self.sentence = None
        self.draw()
        self.highlighted = min(place, len(items) - 1)

    def draw(self) -> None:
        def line(text: str, style: str) -> Content:
            return Content.styled(text, style).truncate(self.room, ellipsis=True)

        self.set_options(
            Content("\n").join([line(objects.one_line(one.name), "bold"), line(about(one), "$foreground 60%")])
            for one in self.items
        )


class BookmarksScreen(ModalScreen[Bookmark | None]):
    """The bookmarks of the server that is open. The answer is the one to go to."""

    AUTO_FOCUS = "OptionList"
    BINDINGS = [
        Binding("e", "rename", "Rename"),
        Binding("delete", "remove", "Remove"),
        Binding("slash", "find", "Find"),
        Binding("escape", "dismiss(None)", "Back"),
    ]
    EMPTY = (
        "No bookmarks here yet.\n\nPress * on an item, a community, a collection, a search or a list from A to Z, "
        "and it stays here for the next time."
    )

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(f"Bookmarks · {objects.one_line(self.settings.name_of(self.app.address))}")
            yield Input(placeholder="Some words of the name", classes="box")
            yield BookmarkList(classes="box")
            yield Static(f"They are in {self.settings.path()}", classes="note", markup=False)
        yield Footer()

    @property
    def settings(self) -> Settings:
        return self.app.settings

    @property
    def list(self) -> BookmarkList:
        return self.query_one(BookmarkList)

    def on_mount(self) -> None:
        self.show()

    def show(self) -> None:
        words = self.query_one(Input).value.lower().split()
        every_one = self.settings.of(self.app.address)
        found = [one for one in every_one if all(word in f"{one.name} {about(one)}".lower() for word in words)]
        self.list.show(found, "Nothing here with these words." if every_one else self.EMPTY)
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("rename", "remove"):
            return bool(self.query(BookmarkList)) and self.list.has_focus and self.list.chosen is not None
        return True

    def on_input_changed(self) -> None:
        self.show()

    def on_input_submitted(self) -> None:
        self.list.focus()

    def action_find(self) -> None:
        self.query_one(Input).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self.list.items:
            self.dismiss(self.list.items[event.option_index])

    def action_rename(self) -> None:
        one = self.list.chosen

        async def save(new: dict[str, Any]) -> None:
            if not self.settings.keep(self.app.address, Bookmark(new["name"], one.kind, one.where)):
                raise ServerProblem(f"The file could not be written: {self.settings.path()}")

        form = Form("Rename the bookmark", {"name": Box("Name", one.name, required=True)}, save, hint=about(one))
        self.app.push_screen(form, lambda done: self.show() if done else None)

    def action_remove(self) -> None:
        ask_to_remove(self.app, self.list.chosen, then=self.show)
