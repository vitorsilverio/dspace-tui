"""The kinds of items that a repository has, and what is related to an item.

A repository can have people, projects or journals as items, each of its kind, and relationships between them. Then
the metadata of an item also has values that come from the items related to it, which DSpace calls virtual.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from weakref import WeakKeyDictionary

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

VIRTUAL = re.compile(r"virtual::(\d+)")
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
RELATION = re.compile(r"is([A-Z]\w*?)Of([A-Z]\w*)")
# DSpace gives them to every item, and orders the search with them
NEWEST = "dc.date.accessioned,desc"
# How many of each relation the page of an item has, and how many it asks for by their ids
SHOWN = 5
MOST_IDS = 100


@dataclass(frozen=True)
class Side:
    """A relation, from the side of an item. The names are the ones that the server has."""

    # What the other items are to this one, such as isAuthorOfPublication
    here: str
    # What this one is to them, such as isPublicationOfAuthor
    there: str


@dataclass
class Group:
    """Items that have the same relation with another one."""

    name: str
    total: int
    items: list[DSpaceObject]
    # What finds all of them in a search
    words: str
    # The ids of the items, when they came from the metadata
    linked: frozenset[str] = field(default_factory=frozenset)


def plural(name: str) -> str:
    """Several of a kind, in the words of the repository."""
    words = objects.kind_name(name)
    if words == "Person":
        return "People"
    if words.endswith("y") and words[-2:-1] not in "aeiou":
        return f"{words[:-1]}ies"
    return words if words.endswith("s") else f"{words}s"


def some_of(kind: str, count: int) -> str:
    return f"{count:,} {(objects.kind_name(kind) if count == 1 else plural(kind)).lower()}"


def heading(relation: str, kind: str) -> str:
    """What the items with a relation are to an item of a kind. isPublicationOfAuthor gives Publications as author."""
    if not (found := RELATION.fullmatch(relation)):
        return objects.readable(relation)
    others, role = found.groups()
    return plural(others) if role == kind else f"{plural(others)} as {objects.readable(role).lower()}"


# They don't change while the app is open
_sides: WeakKeyDictionary[AsyncDSpaceClient, dict[str, list[Side]]] = WeakKeyDictionary()


async def sides_of(client: AsyncDSpaceClient, kind: str) -> list[Side]:
    """The relations that the items of a kind can have."""
    known = _sides.setdefault(client, {})
    if kind not in known:
        this = await client.get_entity_type(kind)
        found: dict[Side, None] = {}
        for one in await every(client, client.get_relationship_types_of(this, size=100)):
            left, right = (str((one.links or {})[side].href).rsplit("/", 1)[-1] for side in ("leftType", "rightType"))
            if left == str(this.id):
                found[Side(one.leftwardType, one.rightwardType)] = None
            if right == str(this.id):
                found[Side(one.rightwardType, one.leftwardType)] = None
        known[kind] = list(found)
    return known[kind]


async def find_related(client: AsyncDSpaceClient, item: DSpaceObject) -> list[Group]:
    """What is related to an item, and what its metadata has a link to."""
    kind = objects.kind(item)
    groups: list[Group] = []
    if kind:
        try:
            sides = await sides_of(client, kind)
        except DSpaceApiError as error:
            # A kind that was only written in the metadata
            if error.dspace_error.status != 404:
                raise
            sides = []
        # DSpace writes the relation in the items of both sides, or only in the ones of the side that has few
        ids = {side: ids_in(item, f"relation.{side.here}") for side in sides}
        rest = [side for side in sides if not ids[side]]
        if rest and not (await search(client, " OR ".join(pointing(side, item) for side in rest), size=1)).total:
            rest = []

        async def find(side: Side) -> Group:
            name = heading(side.here, kind)
            # The authors of a publication have an order, and the publications of an author are better by date
            if ids[side] and (found := RELATION.fullmatch(side.here)) and found[2] != kind:
                group = await search(client, pointing(side, item), name)
                if group.total:
                    return group
            if ids[side]:
                return await by_ids(client, name, ids[side], pointing(side, item))
            return await search(client, pointing(side, item), name)

        found = none_failed(await together(find, [side for side in sides if ids[side] or side in rest]))
        groups = [group for group in found if group.items]
    shown = {one.uuid for group in groups for one in group.items} | {
        uuid for name in (item.metadata or {}) if name.startswith("relation.") for uuid in ids_in(item, name)
    }
    links = [uuid for uuid in authorities(item) if uuid not in shown and uuid != item.uuid]
    if links:
        linked = await by_ids(client, "Linked in the metadata", links[:MOST_IDS])
        if linked.items:
            groups.append(linked)
    return groups


def pointing(side: Side, item: DSpaceObject) -> str:
    """The words that find the items that say that they have this relation with an item."""
    return f"relation.{side.there}:{item.uuid}"


def ids_in(item: DSpaceObject, name: str) -> list[str]:
    values = sorted((item.metadata or {}).get(name, []), key=lambda value: value.place or 0)
    return list(dict.fromkeys(value.value for value in values if UUID.fullmatch(value.value or "")))


def authorities(item: DSpaceObject) -> list[str]:
    """The ids that the values of an item have, which can be from other items or only from a list of names."""
    found = (value.authority or "" for values in (item.metadata or {}).values() for value in values)
    return list(dict.fromkeys(one for one in found if UUID.fullmatch(one)))


async def search(client: AsyncDSpaceClient, words: str, name: str = "", size: int = SHOWN) -> Group:
    found = await client.search(query=words, dso_type="item", size=size, sort=NEWEST)
    return Group(name, found.page.totalElements, [hit.object for hit in found.hits], words)


async def by_ids(client: AsyncDSpaceClient, name: str, ids: list[str], many: str = "") -> Group:
    """The items with some ids, in the same order."""
    first = await search(client, f"search.resourceid:({' OR '.join(ids[:SHOWN])})")
    items = sorted(first.items, key=lambda one: ids.index(one.uuid))
    # Someone may not see all of them
    total = len(items) if len(ids) <= SHOWN else len(ids)
    words = f"search.resourceid:({' OR '.join(ids)})" if len(ids) <= MOST_IDS else many
    return Group(name, total, items, words, frozenset(one.uuid for one in items))


async def find_linked(client: AsyncDSpaceClient, authority: str, item: str) -> DSpaceObject:
    """The item that a value of another item leads to."""
    if not (virtual := VIRTUAL.fullmatch(authority)):
        return await client.get_item(authority)
    relationship = await client.get_relationship(virtual[1])
    ends = [str((relationship.links or {})[side].href).rsplit("/", 1)[-1] for side in ("leftItem", "rightItem")]
    return await client.get_item(ends[1] if ends[0] == item else ends[0])


class RelatedList(FormList):
    """The items that are related to another one, under what they are to it."""

    BINDINGS = [Binding("enter", "select", "Open")]

    def show_groups(
        self, groups: list[Group], open_item: Callable[[DSpaceObject], Any], open_all: Callable[[Group], Any]
    ) -> None:
        rows: list[Row] = []
        for group in groups:
            rows.append(Row(group.name, f"{group.total:,}", is_heading=True))
            for item in group.items:
                rows.append(Row(objects.title(item), objects.about(item), open=lambda item=item: open_item(item)))
            if group.total > len(group.items) and group.words:
                rows.append(Row("", f"All {group.total:,}…", open=lambda group=group: open_all(group)))
        self.show(rows)

    def line(self, row: Row, room: int, first: bool) -> Content:
        if row.is_heading:
            return Content.assemble(
                "" if first else "\n", (row.label, "bold $text-accent"), "  ", (row.value, "$foreground 60%")
            )
        if not row.label:
            return Content.styled(row.value, "$foreground 60%")
        value = Content.styled(row.value, "$foreground 60%").truncate(room // 2, ellipsis=True)
        label = Content.styled(row.label, "bold").truncate(room - value.cell_length - 2, ellipsis=True, pad=True)
        return Content.assemble(label, "  ", value)
