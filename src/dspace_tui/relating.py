"""The relationships of an item with the others, to add, sort and remove them."""

from collections.abc import Sequence
from dataclasses import dataclass

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace.dspace_objects import Relationship
from dspace.dspace_objects import RelationshipType
from dspace.relations import CopyMetadata
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.entities import heading
from dspace_tui.manage import ManageScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import NameList
from dspace_tui.rows import Row

# How many of each kind the screen has. An author can have thousands of publications
MOST = 50


@dataclass(frozen=True)
class Way:
    """How an item can be related to another one, from its side."""

    type: RelationshipType
    # What the other one is to this one, such as isAuthorOfPublication
    name: str
    # The kind of the other one
    kind: str
    # Whether the server has this item at the left side
    is_left: bool


@dataclass(frozen=True)
class Link:
    """An item that is related to this one."""

    relationship: Relationship
    item: DSpaceObject
    is_left: bool

    @property
    def place(self) -> int:
        return (self.relationship.leftPlace if self.is_left else self.relationship.rightPlace) or 0


@dataclass(frozen=True)
class Links:
    """The ones that are the same to this item, in their order."""

    name: str
    links: Sequence[Link]
    total: int


def last_id(relationship: Relationship | RelationshipType, link: str) -> str:
    """The id that a link leads to."""
    return str((relationship.links or {})[link].href).rsplit("/", 1)[-1]


async def ways_of(client: AsyncDSpaceClient, kind: str) -> list[Way]:
    """The ways that an item of a kind can be related."""
    kinds = {str(one.id): one.label for one in await every(client, client.get_entity_types(size=100))}
    ways = []
    for one in await every(client, client.get_relationship_types(kind, size=100)):
        left, right = kinds.get(last_id(one, "leftType"), ""), kinds.get(last_id(one, "rightType"), "")
        if left == kind:
            ways.append(Way(one, one.leftwardType, right, True))
        if right == kind:
            ways.append(Way(one, one.rightwardType, left, False))
    return ways


async def find_links(client: AsyncDSpaceClient, item: DSpaceObject, name: str) -> Links:
    page = await client.get_item_relationships(item, name, size=MOST)

    async def read(relationship: Relationship) -> Link:
        is_left = last_id(relationship, "leftItem") == item.uuid
        other = await client.get_item(last_id(relationship, "rightItem" if is_left else "leftItem"))
        return Link(relationship, other, is_left)

    links = none_failed(await together(read, page.objects))
    return Links(name, sorted(links, key=lambda one: one.place), page.page.totalElements)


async def ways_in_use(client: AsyncDSpaceClient, item: DSpaceObject) -> dict[str, str]:
    """The names of the ways that an item is related, by the id of their types."""
    ways = await ways_of(client, objects.kind(item))
    pages = none_failed(await together(lambda way: client.get_item_relationships(item, way.name, size=1), ways))
    totals = [page.page.totalElements for page in pages]
    names = [f"{heading(way.name, objects.kind(item))} ({many:,})" for way, many in zip(ways, totals, strict=True)]
    return {str(way.type.id): name for way, name, many in zip(ways, names, totals, strict=True) if many}


async def find_relationship(
    client: AsyncDSpaceClient, item: DSpaceObject, way: Way, other: DSpaceObject
) -> Relationship | None:
    """The relationship that two items already have."""
    found = await client.find_relationships(way.type, way.name, item, [other], size=1)
    return next(iter(found.objects), None)


async def relate(client: AsyncDSpaceClient, item: DSpaceObject, way: Way, other: DSpaceObject) -> Relationship:
    left, right = (item, other) if way.is_left else (other, item)
    return await client.create_relationship(way.type, left, right)


def item_line(item: DSpaceObject) -> Content:
    return Content.assemble(objects.title(item), "  ", (objects.about(item), "$foreground 60%"))


class RelationsScreen(ManageScreen):
    """The items that are related to this one."""

    BINDINGS = [
        Binding("a", "add", "Relate another"),
        Binding("shift+up,K", "move(-1)", "Move up", show=False),
        Binding("shift+down,J", "move(1)", "Move down", show=False),
    ]
    NAME = "Related items"
    LIST = NameList

    def __init__(self, obj: DSpaceObject, tab: str, only: str = ""):
        super().__init__(obj, tab)
        # The name of the relationship, for the forms that ask for one of them
        self.only = only
        self.kind = objects.kind(obj)
        self.ways: list[Way] = []
        self.groups: list[Links] = []
        # Which one is in each line
        self.places: list[tuple[Links, int] | None] = []

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.find)
        if found is not None:
            self.ways, self.groups = found
            self.show()

    async def find(self) -> tuple[list[Way], list[Links]]:
        client = self.client
        ways = [way for way in await ways_of(client, self.kind) if self.only in ("", way.name)]
        names = dict.fromkeys(way.name for way in ways)
        found = none_failed(await together(lambda name: find_links(client, self.obj, name), names))
        return ways, [links for links in found if links.links]

    def show(self) -> None:
        rows, self.places = [], []
        for group in self.groups:
            count = f"the first {len(group.links):,} of {group.total:,}" if group.total > len(group.links) else ""
            title = heading(group.name, self.kind)
            rows.append(Row(title, count, is_heading=True))
            self.places.append(None)
            for place, link in enumerate(group.links):
                rows.append(self.row(title, link))
                self.places.append((group, place))
        self.show_rows(rows, "Nothing is related to this item yet. Press a to relate it to another one.")

    def row(self, title: str, link: Link) -> Row:
        item = link.item
        return Row(
            objects.title(item),
            objects.about(item),
            help=f"{objects.title(item)}\n\n{title}\n\nPress K or J to move it up or down, and del to take it out.",
            open=lambda: self.app.open_item(item),
            delete=lambda: self.ask_remove(link),
        )

    def name_of(self, way: Way) -> str:
        name = heading(way.name, self.kind)
        # The same name can be for two kinds
        is_twin = sum(one.name == way.name for one in self.ways) > 1
        return f"{name} ({objects.kind_name(way.kind).lower()})" if is_twin else name

    def action_add(self) -> None:
        choices = {str(place): self.name_of(way) for place, way in enumerate(self.ways)}
        if not choices:
            self.notify("This repository has no relationships for this kind of item.", severity="warning")
            return
        self.app.push_screen(
            Choice("What to add", choices), lambda chosen: self.find_other(self.ways[int(chosen)]) if chosen else None
        )

    def find_other(self, way: Way) -> None:
        here = {link.item.uuid for group in self.groups if group.name == way.name for link in group.links}

        async def find(text: str) -> list[DSpaceObject]:
            words = f'search.entitytype:"{way.kind}"' + (f" AND ({text})" if text else "")
            found = await self.client.search(query=words, dso_type="item", size=30)
            items = [hit.object for hit in found.hits]
            return [one for one in items if one.uuid not in here and one.uuid != self.obj.uuid]

        def chosen(item: DSpaceObject | None) -> None:
            if item:
                self.change(self.relate, way, item)

        self.app.push_screen(Finder(self.name_of(way), "Type to find it", find, item_line), chosen)

    async def relate(self, way: Way, other: DSpaceObject) -> None:
        if await find_relationship(self.client, self.obj, way, other):
            # The server would only say that something went wrong
            raise ServerProblem("They are related already.")
        await relate(self.client, self.obj, way, other)

    def ask_remove(self, link: Link) -> None:
        here = CopyMetadata.LEFT if link.is_left else CopyMetadata.RIGHT
        choices = {
            here: "Take it out, but keep its name here as text",
            CopyMetadata.NONE: "Take it out, with its name",
            CopyMetadata.ALL: "Take it out, and keep the names in both",
        }

        def remove(how: str | None) -> None:
            if how:
                self.change(self.client.delete_relationship, link.relationship, CopyMetadata(how))

        self.app.push_screen(Choice(f"No longer related: {objects.title(link.item)}", choices), remove)

    def action_move(self, by: int) -> None:
        widget = self.query_one("#form", FormList)
        here = self.places[widget.highlighted] if self.places and widget.highlighted is not None else None
        if here is None:
            return
        group, place = here
        if 0 <= place + by < len(group.links):
            link, other = group.links[place], group.links[place + by]
            side = "leftPlace" if link.is_left else "rightPlace"
            # The cursor goes with it
            widget.highlighted += by
            changed = link.relationship.model_copy(update={side: other.place})
            self.change(self.client.update_relationship, changed)
